"""Small device-bound suite client. No Pacer strategy or game code is imported."""
from __future__ import annotations
import logging
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import uuid
from http.client import IncompleteRead
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler

from desktop.product_updates import (contained, read_json, write_json, installation, UpdateError,
                                     community_installation)
from desktop.update_connectivity import observed_request, observed_phase, transport_failure, diagnose
from desktop import service_transport as transport

_logger = logging.getLogger(__name__)

PUBLIC_CONFIG='config/public-update.json'
COMMUNITY_ORIGIN='https://maauma-community-updates.2234198378.workers.dev'
COMMUNITY_COS='https://maauma-downloads-1508966578.cos.ap-guangzhou.myqcloud.com'
COMMUNITY_PREVIEW_CATALOG=COMMUNITY_COS+'/public/community/preview/catalog.json'
COMMUNITY_STABLE_CATALOG=COMMUNITY_COS+'/public/community/stable/catalog.json'
COMMUNITY_CATALOGS={
    '/v1/public/catalog?channel=preview': COMMUNITY_PREVIEW_CATALOG,
    '/v1/public/catalog?channel=stable': COMMUNITY_STABLE_CATALOG,
}
GITHUB_FEED='https://raw.githubusercontent.com'
GITHUB_CATALOGS={f'/v1/public/catalog?channel={channel}':f'{GITHUB_FEED}/Chuanye-0v0/MaaUma-Base/main/release/github-{channel}.json'
                 for channel in ('preview','stable')}
CONFIG='config/private-service.json'
AUTH='config/private-service-auth.json'
RECEIPT='config/distribution-receipt.json'
PRODUCTS={'umaa-public','uma-cut'}
DOWNLOAD_SOURCES={'auto','cos','origin'}
STORAGE_POLICY='config/pacer-storage-policy.json'
STORAGE_POLICY_SCHEMA='maauma.pacer_storage_policy.v1'
_POLICY_READ=object()


class ServiceError(RuntimeError):
    pass


def service_base(value):
    value=str(value).strip().rstrip('/')
    parsed=urlsplit(value)
    local=parsed.scheme=='http' and parsed.hostname in {'127.0.0.1','localhost','::1'}
    if (not(local or parsed.scheme=='https') or not parsed.hostname or parsed.username
            or parsed.password or parsed.query or parsed.fragment or parsed.path):
        raise ServiceError('invalid_service_address')
    return value


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise ServiceError('service_redirect_rejected')


def _safe_identity_diagnostic(value,*,returncode=None):
    diag={}
    if isinstance(value,dict):
        stage=value.get('stage')
        if isinstance(stage,str) and re.fullmatch(r'[a-z][a-z0-9_]{0,47}',stage):
            diag['stage']=stage
        error_type=value.get('error_type')
        if isinstance(error_type,str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}',error_type):
            diag['error_type']=error_type
        for key in ('win32_error','hresult'):
            num=value.get(key)
            if type(num) is int and num!=0:
                diag[key]=num
    if type(returncode) is int and returncode!=0:
        diag['returncode']=returncode
    return diag


def _identity_error(code,diag=None):
    error=ServiceError(code)
    if diag:
        error.identity_diagnostic=diag
    return error


def _legacy_only(root):
    if community_installation(root):
        raise ServiceError('community_feature_unavailable')


def identity_helper(root,action,**fields):
    _legacy_only(root)
    executable=Path(root)/'MaaUmaIdentity.exe'
    if os.name!='nt' or not executable.is_file():
        raise _identity_error('device_identity_unavailable',{'stage':'helper_missing'})
    try:
        environment=dict(os.environ,DOTNET_ROOT=str(Path(root)/'dotnet'),DOTNET_MULTILEVEL_LOOKUP='0')
        completed=subprocess.run([str(executable),'--device-identity'],cwd=root,
            input=json.dumps({'action':action,**fields},ensure_ascii=False),encoding='utf8',
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=8,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),env=environment)
    except subprocess.TimeoutExpired:
        raise _identity_error('device_identity_unavailable',{'stage':'helper_timeout'}) from None
    except OSError:
        raise _identity_error('device_identity_unavailable',{'stage':'helper_exec'}) from None
    if len(completed.stdout)>4*1024**2:
        raise _identity_error('device_identity_unavailable',{'stage':'helper_output_too_large','returncode':completed.returncode} if completed.returncode else {'stage':'helper_output_too_large'})
    try:
        raw_out=completed.stdout.lstrip('\ufeff').strip()
        value=json.loads(raw_out)
    except ValueError:
        raise _identity_error('device_identity_unavailable',_safe_identity_diagnostic({'stage':'helper_output'},returncode=completed.returncode)) from None
    if not isinstance(value,dict) or value.get('ok') is not True:
        code=value.get('code') if isinstance(value,dict) else None
        resolved=code if code in {'device_changed','device_key_unreadable','device_credentials_unreadable','device_identity_unavailable'} else 'device_identity_unavailable'
        raise _identity_error(resolved,_safe_identity_diagnostic(value,returncode=completed.returncode))
    if completed.returncode:
        raise _identity_error('device_identity_unavailable',_safe_identity_diagnostic({'stage':'helper_exit'},returncode=completed.returncode))
    return value


def identity(root):
    value=identity_helper(root,'identity')
    if not re.fullmatch('[a-f0-9]{64}',str(value.get('device_id',''))) or not isinstance(value.get('public_key'),str):
        raise ServiceError('device_identity_unavailable')
    return {key:value[key] for key in ('device_id','public_key')}


def signed_headers(root,method,path,data=b'',token=''):
    if method not in {'GET','POST'} or not path.startswith('/v1/') or any(c in path for c in '\r\n'):
        raise ServiceError('invalid_service_path')
    timestamp=str(int(time.time()));nonce=uuid.uuid4().hex
    canonical='\n'.join(('MaaUma-Device-v1',timestamp,nonce,method,path,
        hashlib.sha256(data).hexdigest(),hashlib.sha256(token.encode('utf8')).hexdigest()))
    value=identity_helper(root,'sign',message_base64=base64.b64encode(canonical.encode('utf8')).decode('ascii'))
    signature=value.get('signature')
    try:
        if len(base64.b64decode(signature,validate=True))!=64:raise ValueError()
    except (TypeError,ValueError):raise ServiceError('device_identity_unavailable') from None
    return {'X-MaaUma-Time':timestamp,'X-MaaUma-Nonce':nonce,'X-MaaUma-Signature':signature}


def seal(root,value):
    raw=json.dumps(value,ensure_ascii=False,separators=(',',':')).encode('utf8')
    response=identity_helper(root,'seal',payload_base64=base64.b64encode(raw).decode('ascii'))
    return {'schema_version':'uma.private_service_auth.v2','protection':'windows-user-dpapi-v1','encrypted':response['encrypted']}


def unseal(root,value):
    if value.get('schema_version')!='uma.private_service_auth.v2' or value.get('protection')!='windows-user-dpapi-v1':
        raise ServiceError('device_credentials_unreadable')
    response=identity_helper(root,'unseal',encrypted=value.get('encrypted'))
    try:
        value=json.loads(base64.b64decode(response['payload_base64'],validate=True).decode('utf8'))
        if not isinstance(value,dict):raise ValueError()
    except (KeyError,TypeError,ValueError):raise ServiceError('device_credentials_unreadable') from None
    return value


def _transport_call(function,*args,**kwargs):
    try:return function(*args,**kwargs)
    except transport.TransportError as error:raise ServiceError(str(error)) from None


def _config_value(raw):
    value=json.loads(raw.decode('utf-8-sig')) if raw else {}
    if not value.get('base_url'):raise ServiceError('service_not_configured')
    value['base_url']=service_base(value['base_url'])
    if value.get('channel') not in {'preview','stable'}:raise ServiceError('invalid_channel')
    value['download_source']=_download_source(value.get('download_source','auto'))
    if value.get('api_transport','cn') not in {'cn','overseas'}:raise ServiceError('invalid_transport_preference')
    return value


def _community_origin(value):
    # Local previews still carry the old default. Never ask the legacy
    # component feed to upgrade a single-package installation.
    if value in (COMMUNITY_ORIGIN, transport.APPROVED_CN_ORIGIN, transport.LEGACY_ORIGIN):
        return COMMUNITY_ORIGIN
    return _transport_call(transport.approved_target, value)


def config(root):
    if community_installation(root):
        # No origin migration, DPAPI, identity helper or legacy token reads.
        path=contained(root,PUBLIC_CONFIG)
        if not path.is_file():
            # The 0.7 installer preserves the entire config directory. An
            # upgraded client can use anonymous updates before its first save.
            return dict(base_url=COMMUNITY_ORIGIN, channel='preview',
                        download_source='auto', api_transport='cn')
        value=_config_value(path.read_bytes())
        value['base_url']=_community_origin(value['base_url'])
        return value
    return _config_value(_transport_call(transport.snapshot,root)[CONFIG])


def _download_source(value):
    if not isinstance(value,str) or value not in DOWNLOAD_SOURCES:raise ServiceError('invalid_download_source')
    return value


def configure(root,base_url,channel='preview',download_source=None,api_transport=None):
    base=service_base(base_url)
    if channel not in {'stable','preview'}:raise ServiceError('invalid_channel')
    if community_installation(root):
        base=_community_origin(base)
        path=contained(root,PUBLIC_CONFIG)
        previous=read_json(path) if path.is_file() else {}
        source=_download_source(previous.get('download_source','auto') if download_source is None else download_source)
        preference=previous.get('api_transport','cn') if api_transport is None else api_transport
        if preference not in {'cn','overseas'}:raise ServiceError('invalid_transport_preference')
        cfg=dict(base_url=base,channel=channel,download_source=source,api_transport=preference)
        try:
            prior=config(root)  # Includes community defaults and migrated aliases.
        except (ServiceError,UpdateError,OSError,ValueError):
            prior={}
        write_json(path,cfg)
        if any(prior.get(key, 'cn' if key == 'api_transport' else None) != item for key, item in cfg.items()):
            from desktop.maauma_components_parts.tickets import forget_prepared
            forget_prepared(root)
        return dict(ok=True,status='configured',**cfg)
    with transport.guard(root):
        _transport_call(transport.recover,root)
        path=contained(root,CONFIG);previous=read_json(path) if path.exists() else {}
        source=_download_source(previous.get('download_source','auto') if download_source is None else download_source)
        preference=previous.get('api_transport','cn') if api_transport is None else api_transport
        if preference not in {'cn','overseas'}:raise ServiceError('invalid_transport_preference')
        write_json(path,{'schema_version':'uma.private_service_config.v1','base_url':base,'channel':channel,
            'download_source':source,'api_transport':preference})
        if previous.get('base_url')!=base:
            for name in (AUTH,RECEIPT):contained(root,name).unlink(missing_ok=True)
    return {'ok':True,'status':'configured','base_url':base,'channel':channel,'download_source':source}


def credentials(root,product='umaa-public'):
    _legacy_only(root)
    if product not in PRODUCTS:raise ServiceError('wrong_product')
    state=_transport_call(transport.snapshot,root);cfg=_config_value(state[CONFIG])
    if not state[AUTH]:raise ServiceError('activation_required')
    value=unseal(root,json.loads(state[AUTH].decode('utf-8-sig')));current=identity(root)
    if value.get('base_url')!=cfg['base_url'] or product not in value.get('products',[]):raise ServiceError('activation_required')
    if value.get('device_id')!=current['device_id']:raise ServiceError('device_changed')
    if value.get('public_key')!=current['public_key']:raise ServiceError('device_key_mismatch')
    if not re.fullmatch(r'md_[A-Za-z0-9._~-]{32,252}',str(value.get('access_token',''))):
        raise ServiceError('device_credentials_unreadable')
    return value


@observed_request
def wire(root,path,body=None,*,authenticated=True,product='umaa-public',timeout=45,binary=False,download_source=None):
    _legacy_only(root)
    if authenticated:_ensure_transport(root,timeout=timeout)
    cfg=config(root)
    origins=_transport_call(transport.api_origins,cfg,binary=binary,anonymous=not authenticated)
    return _transport_call(transport.attempt,origins,lambda base:_wire_origin(root,base,path,body,
        authenticated=authenticated,product=product,timeout=timeout,binary=binary,download_source=download_source))


def _wire_origin(root,base,path,body=None,*,authenticated=True,product='umaa-public',timeout=45,
                 binary=False,download_source=None,_token=None,_signed=True):
    cfg=config(root)
    token=(credentials(root,product)['access_token'] if authenticated else '') if _token is None else _token
    data=json.dumps(body,ensure_ascii=False,separators=(',',':')).encode('utf8') if body is not None else b''
    method='POST' if body is not None else 'GET'
    headers={'Accept':'application/json','User-Agent':'MaaUma-Suite/1'}
    if _signed:headers.update(signed_headers(root,method,path,data,token))
    if token:headers['Authorization']='Bearer '+token
    if body is not None:headers['Content-Type']='application/json'
    if binary:headers['X-MaaUma-Download-Source']=_download_source(cfg['download_source'] if download_source is None else download_source)
    request=Request(base+path,data=data if body is not None else None,headers=headers,method=method)
    try:
        handlers=(ProxyHandler({}),) if transport.direct_cn_api(dict(cfg,base_url=base),binary=binary) else ()
        response=build_opener(NoRedirect(),*handlers).open(request,timeout=timeout)
        if binary:return response
        with response:raw=response.read(2*1024**2+1)
        if len(raw)>2*1024**2:raise ServiceError('service_mismatch')
        value=json.loads(raw.decode('utf-8-sig'))
    except HTTPError as error:
        try:code=json.loads(error.read(8192)).get('code')
        except (ValueError,OSError):code=None
        raise transport.mark(transport_failure(ServiceError(code if isinstance(code,str) and re.fullmatch('[a-z0-9_]{1,80}',code) else 'service_unavailable'),error),error,code) from None
    except (OSError,ValueError) as error:raise transport.mark(transport_failure(ServiceError('service_unavailable'),error),error) from None
    if not isinstance(value,dict) or value.get('ok') is not True:raise ServiceError('service_mismatch')
    return value


def github_catalog_enabled(root,cfg):
    return (cfg.get('base_url') == COMMUNITY_ORIGIN and cfg.get('download_source') == 'auto'
            and not os.environ.get('MAAUMA_SESSION_CATALOG','').strip()
            and community_installation(root))


@observed_request
def public_wire(root,path,*,timeout=45,binary=False,download_source=None):
    cfg=config(root)
    if cfg['base_url']==COMMUNITY_ORIGIN:
        origins=(COMMUNITY_ORIGIN,)
        if not binary and path in COMMUNITY_CATALOGS:
            if github_catalog_enabled(root, cfg):
                try:
                    return _public_wire_origin(root, GITHUB_FEED, path, timeout=min(timeout, 8))
                except ServiceError as exc:
                    # GitHub may be unreachable or the new catalog not published
                    # yet. Do not silently replace a malformed or untrusted feed.
                    status = getattr(exc, 'network_diagnostics', {}).get('http_status')
                    if (not getattr(exc, 'maauma_transport_retryable', False)
                            and status not in (403, 404, 408, 429, 500, 502, 503, 504)):
                        raise
            origins=((COMMUNITY_ORIGIN, COMMUNITY_COS) if cfg.get('api_transport')=='overseas'
                     else (COMMUNITY_COS, COMMUNITY_ORIGIN))
    else:
        origins=_transport_call(transport.api_origins,cfg,binary=binary,anonymous=True)
    return _transport_call(transport.attempt,origins,lambda base:_public_wire_origin(root,base,path,timeout=timeout,binary=binary,download_source=download_source))


def _public_wire_origin(root,base,path,*,timeout=45,binary=False,download_source=None):
    """Read the explicitly public base feed without a device or a grant."""
    if not re.fullmatch(r'/v1/public/(?:catalog\?channel=(?:stable|preview)|downloads/[1-9][0-9]{0,19}|patches\?from_version=[0-9A-Za-z.+_%-]+&to_version=[0-9A-Za-z.+_%-]+&channel=(?:stable|preview)|patches/fp_[0-9a-f]{32}/download)',str(path)):
        raise ServiceError('invalid_public_service_path')
    cfg=config(root)
    headers={'Accept':'application/octet-stream' if binary else 'application/json','User-Agent':'MaaUma-Suite/1'}
    if binary:headers['X-MaaUma-Download-Source']=_download_source(cfg['download_source'] if download_source is None else download_source)
    if base==GITHUB_FEED:
        if binary or path not in GITHUB_CATALOGS:
            raise ServiceError('invalid_public_service_path')
        url = GITHUB_CATALOGS[path]
    elif base==COMMUNITY_COS:
        if binary or path not in COMMUNITY_CATALOGS:
            raise ServiceError('invalid_public_service_path')
        url=COMMUNITY_CATALOGS[path]
    else:
        url=base+path
    request=Request(url,headers=headers,method='GET')
    try:
        direct_cos=base==COMMUNITY_COS and cfg.get('api_transport','cn')=='cn'
        handlers=(ProxyHandler({}),) if direct_cos or (base != GITHUB_FEED and
            transport.direct_cn_api(dict(cfg,base_url=base),binary=binary)) else ()
        response=build_opener(NoRedirect(),*handlers).open(request,timeout=timeout)
        if binary:return response
        with response:raw=response.read(2*1024**2+1)
        if len(raw)>2*1024**2:raise ServiceError('service_mismatch')
        value=json.loads(raw.decode('utf-8-sig'))
    except HTTPError as error:
        try:code=json.loads(error.read(8192)).get('code')
        except (ValueError,OSError):code=None
        raise transport.mark(transport_failure(ServiceError(code if isinstance(code,str) and re.fullmatch('[a-z0-9_]{1,80}',code) else 'service_unavailable'),error),error,code) from None
    except IncompleteRead as error:
        raise transport.mark(transport_failure(ServiceError('service_unavailable'),error),ConnectionError()) from None
    except (OSError,ValueError) as error:raise transport.mark(transport_failure(ServiceError('service_unavailable'),error),error) from None
    if not isinstance(value,dict) or value.get('ok') is not True:raise ServiceError('service_mismatch')
    if base==GITHUB_FEED:
        expected = path.rsplit('=',1)[-1]
        if (value.get('channel') != expected or value.get('schema_version')!='maauma.public_catalog.v1'
                or value.get('components') != [] or not isinstance(value.get('patches'),dict)
                or not isinstance(value.get('base'),dict) or value['base'].get('channel') != expected
                or value['base'].get('product_id') != 'umaa-public'):
            raise ServiceError('service_mismatch')
    return value


def api_path(root,value):
    return _transport_call(transport.api_path,config(root),value)


def migrate_service_transport(root,target=None,*,timeout=45):
    _legacy_only(root)
    return _transport_call(transport.migrate,root,target,config_loader=config,
        credentials_loader=lambda value:credentials(value,'umaa-public'),sealer=seal,
        request_info=lambda base:_wire_origin(root,base,'/v1/info',authenticated=False,_signed=False,timeout=timeout),
        request_license=lambda base,auth,product:_wire_origin(root,base,
            '/v1/license/check?'+urlencode({'product_id':product}),product=product,_token=auth['access_token'],timeout=timeout),
        receipt_validator=lambda value,product:validate_receipt(value,product=product,kind='activation'))


def _ensure_transport(root,*,timeout=45):
    selected=transport.policy()
    if selected.cn_origin is None:return
    cfg=config(root)
    if cfg['base_url']!=selected.legacy_origin:return
    state=_transport_call(transport.snapshot,root)
    if not state[AUTH] or json.loads(state[AUTH].decode('utf-8-sig'))=={}:return
    try:migrate_service_transport(root,selected.cn_origin,timeout=timeout)
    except ServiceError as error:
        if getattr(error,'maauma_transport_retryable',False) is not True:raise
        # A failed target proof never changes cfg/auth. Use the original route.


@observed_phase('public_catalog')
def public_catalog(root):
    cfg=config(root)
    result=public_wire(root,'/v1/public/catalog?'+urlencode({'channel':cfg['channel']}))
    if (result.get('schema_version')!='maauma.public_catalog.v1' or 'base' not in result or result.get('components')!=[]
            or result.get('base') is not None and (not isinstance(result['base'],dict)
                or result['base'].get('product_id')!='umaa-public')):
        raise ServiceError('service_mismatch')
    if 'patches' in result and community_installation(root) and not isinstance(result['patches'],dict):
        raise ServiceError('service_mismatch')
    return result


def validate_receipt(value,*,product=None,kind=None):
    if (not isinstance(value,dict) or value.get('schema_version')!='uma.distribution_receipt.v1'
            or value.get('product_id') not in PRODUCTS or product and value.get('product_id')!=product
            or value.get('kind') not in {'activation','package'} or kind and value.get('kind')!=kind
            or not re.fullmatch(r'MU-(?:[0-9A-F]{4}-){3}[0-9A-F]{4}',str(value.get('trace_id','')))
            or not re.fullmatch('[0-9a-f]{64}',str(value.get('signature','')))):
        raise ServiceError('distribution_receipt_invalid')
    try:uuid.UUID(value['receipt_id'])
    except (KeyError,ValueError,TypeError):raise ServiceError('distribution_receipt_invalid') from None
    if kind=='package' and (not value.get('version') or not re.fullmatch('[0-9a-f]{64}',str(value.get('base_sha256','')))):
        raise ServiceError('distribution_receipt_invalid')
    return value


def save_activation(root,response,current,product='umaa-public'):
    _legacy_only(root)
    if (product not in response.get('products',[]) or not response.get('binding_id')
            or response.get('device_id')!=current['device_id']
            or not re.fullmatch(r'md_[A-Za-z0-9._~-]{32,252}',str(response.get('access_token','')))):
        raise ServiceError('service_mismatch')
    receipt=validate_receipt(response.get('distribution_receipt'),product=product,kind='activation')
    value={key:response[key] for key in ('access_token','client_id','products','allow_preview','binding_id','device_id')}
    value.update(schema_version='uma.private_service_auth_payload.v2',base_url=config(root)['base_url'],
                 public_key=current['public_key'],distribution_receipt=receipt)
    write_json(contained(root,AUTH),seal(root,value));write_json(contained(root,RECEIPT),receipt)
    return value


def activate(root,invite_code,*,automatic=True,progress=None):
    _legacy_only(root)
    if not isinstance(invite_code,str) or not 12<=len(invite_code.strip())<=160:raise ServiceError('invite_invalid')
    info=wire(root,'/v1/info',authenticated=False)
    if info.get('schema_version')!='uma.private_service.v1' or info.get('device_binding')!='one-computer-v1':
        raise ServiceError('service_mismatch')
    current=identity(root)
    response=wire(root,'/v1/activate',{'invite_code':invite_code.strip(),'product_id':'umaa-public',**current},authenticated=False)
    value=save_activation(root,response,current)
    cfg=config(root)
    if value.get('allow_preview') is not True and cfg['channel']=='preview':
        # Keep the successful same-origin activation. The next catalog request
        # must use the permitted channel, rather than only changing a UI label.
        cfg['channel']='stable';write_json(contained(root,CONFIG),cfg)
    answer={'ok':True,'status':'activated','products':value['products'],
            'allow_preview':value.get('allow_preview') is True,'channel':cfg['channel'],
            'trace_id':value['distribution_receipt']['trace_id']}
    if automatic and 'uma-cut' in value['products']:
        from desktop.maauma_components import prepare
        try:answer['component']=prepare(root,mode='pacer',progress=progress)
        except (ServiceError,UpdateError,OSError,ValueError) as error:
            answer['component']={'ok':False,'status':'download_failed','code':str(error)
                                 if isinstance(error,(ServiceError,UpdateError)) else 'component_prepare_failed'}
    return answer


@observed_phase('license_check')
def license_check(root,product='umaa-public'):
    auth=credentials(root,product)
    response=wire(root,'/v1/license/check?'+urlencode({'product_id':product}),product=product)
    if any(response.get(key)!=auth.get(key) for key in ('client_id','binding_id','device_id')) or response.get('product_id')!=product:
        raise ServiceError('service_mismatch')
    duration=response.get('valid_for_seconds')
    if type(duration) is not int or duration<=0:raise ServiceError('service_mismatch')
    return {'ok':True,'status':'license_valid','product_id':product,'valid_for_seconds':min(300,duration)}


@observed_phase('authorized_catalog')
def catalog(root,*,base_version=None):
    if community_installation(root):return public_catalog(root)
    if base_version is None:base_version=installation(root)[2]['version']
    cfg=config(root)
    result=wire(root,'/v1/suite/catalog?'+urlencode({'base_version':base_version,'channel':cfg['channel']}))
    if not isinstance(result.get('components'),list):raise ServiceError('service_mismatch')
    return result


def verify_receipt(root,receipt):
    receipt=validate_receipt(receipt,kind='package')
    result=wire(root,'/v1/suite/receipts/verify',{'receipt':receipt},product=receipt['product_id'])
    if result.get('verified') is not True or any(result.get(k)!=receipt.get(k) for k in ('trace_id','product_id','version','base_sha256')):
        raise ServiceError('distribution_receipt_unverified')
    return True


def patch_catalog(root,*,kind,from_version,to_version,base_version):
    """Optional transfer lookup, after the ordinary authorized target selection."""
    from desktop.product_updates import version_parts
    for version in (from_version,to_version,base_version):version_parts(version)
    channel=config(root)['channel']
    if kind=='base':
        path='/v1/public/patches?'+urlencode({'from_version':from_version,'to_version':to_version,'channel':channel})
        value=public_wire(root,path,timeout=8) if community_installation(root) else public_wire(root,path)
    elif kind=='pacer':
        path='/v1/suite/patches/pacer?'+urlencode({'from_version':from_version,'to_version':to_version,
                                               'base_version':base_version,'channel':channel})
        value=wire(root,path,product='uma-cut')
    else:raise ServiceError('wrong_product')
    if value.get('schema_version')!='maauma.patch_catalog.v1' or 'patch' not in value:raise ServiceError('service_mismatch')
    return value['patch']


def mirrorchyan_route(cfg):
    """Older update helpers contain only the core updater modules."""
    try:
        from desktop.mirrorchyan import route_for
    except ModuleNotFoundError as exc:
        if exc.name != 'desktop.mirrorchyan':
            raise
        return None
    return route_for(cfg)


def info(root):
    from desktop.maauma_components import last_update_result, pending_rollback_ticket, retryable_ticket
    if community_installation(root):
        from desktop.maauma_components_parts.tickets import prepared_update
        try:
            cfg=config(root)
        except (ServiceError,UpdateError,OSError,ValueError):
            cfg={}
        ready, version = prepared_update(root, cfg)
        return dict(ok=True,status='service_info',edition='community',
                    mirrorchyan_available=mirrorchyan_route(cfg) is not None,
                    configured=bool(cfg) and contained(root,PUBLIC_CONFIG).is_file(),
                    base_url=cfg.get('base_url'),channel=cfg.get('channel','preview'),
                    download_source=cfg.get('download_source','auto'),api_transport=cfg.get('api_transport','cn'),
                    modules={'components':{}},last_update_result=last_update_result(root),
                    prepared_ticket=ready,prepared_version=version,
                    retryable_ticket=retryable_ticket(root),pending_rollback_ticket=pending_rollback_ticket(root),
                    update_from_main_installation=bool(os.environ.get('MAAUMA_SESSION_CATALOG','').strip()))
    try:cfg=config(root)
    except ServiceError:return {'ok':True,'status':'service_info','configured':False,'activated':False,
                               'products':[],'allow_preview':False,
                               'last_update_result':last_update_result(root),
                               'retryable_ticket':retryable_ticket(root),
                               'pending_rollback_ticket':pending_rollback_ticket(root)}
    try:auth=credentials(root);active=True
    except (ServiceError,UpdateError,OSError,ValueError):auth={};active=False
    state=contained(root,'config/maauma-modules.json')
    return {'ok':True,'status':'service_info','configured':True,'activated':active,
            'base_url':cfg['base_url'],'channel':cfg['channel'],'download_source':cfg['download_source'],'products':auth.get('products',[]),
            'allow_preview':active and auth.get('allow_preview') is True,
            'trace_id':auth.get('distribution_receipt',{}).get('trace_id'),
            'modules':read_json(state) if state.is_file() else {'components':{}},
            'authorization_root':str(Path(root).resolve()),
            'last_update_result':last_update_result(root),
            'retryable_ticket':retryable_ticket(root),
            'pending_rollback_ticket':pending_rollback_ticket(root)}


def _storage_policy_path(root):
    """Inspect only the local preference; never enter service authentication."""
    import stat
    root=Path(root).absolute()
    path=root/STORAGE_POLICY
    for item in (root,root/'config',path):
        if item.is_symlink():raise UpdateError('linked_storage_policy')
        if not item.exists():continue
        details=item.lstat()
        if getattr(details,'st_file_attributes',0)&0x400:
            raise UpdateError('linked_storage_policy')
        if item==path:
            if not stat.S_ISREG(details.st_mode) or details.st_nlink!=1:
                raise UpdateError('invalid_storage_policy_path')
        elif not stat.S_ISDIR(details.st_mode):
            raise UpdateError('invalid_storage_policy_path')
    return contained(root,STORAGE_POLICY)


def pacer_storage_policy(root,retention_minutes=_POLICY_READ):
    """Read or save a standalone local cleanup preference, without device access."""
    empty={'schema_version':STORAGE_POLICY_SCHEMA,'retention_minutes':None,'status':'unavailable'}
    if retention_minutes is not _POLICY_READ and (
            type(retention_minutes)is not int or retention_minutes not in {30,120}):
        return {'ok':False,'status':'invalid_retention_minutes','code':'invalid_retention_minutes',
                'pacer_storage_policy':empty}
    temporary=None
    try:
        path=_storage_policy_path(root)
        policy={'schema_version':STORAGE_POLICY_SCHEMA,'retention_minutes':120}
        saved=path.exists()
        if saved:
            if path.stat().st_size>65536:raise UpdateError('invalid_storage_policy')
            policy=read_json(path)
            if (policy.get('schema_version')!=STORAGE_POLICY_SCHEMA
                    or type(policy.get('retention_minutes'))is not int
                    or policy['retention_minutes']not in {30,120}):
                raise UpdateError('invalid_storage_policy')
        if retention_minutes is not _POLICY_READ:
            policy={'schema_version':STORAGE_POLICY_SCHEMA,'retention_minutes':retention_minutes}
            path.parent.mkdir(parents=True,exist_ok=True)
            path=_storage_policy_path(root)
            temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
            with temporary.open('x',encoding='utf8')as stream:
                stream.write(json.dumps(policy,ensure_ascii=False,indent=2)+'\n')
            _storage_policy_path(root)
            os.replace(temporary,path)
            saved=True
        return {'ok':True,'status':'pacer_storage_policy_saved'if retention_minutes is not _POLICY_READ else'pacer_storage_policy',
                'pacer_storage_policy':{**policy,'status':'saved'if saved else'default'}}
    except (OSError,ValueError,UpdateError)as error:
        code=str(error)if isinstance(error,UpdateError)else'storage_policy_unavailable'
        return {'ok':False,'status':'pacer_storage_policy_unavailable','code':code,'pacer_storage_policy':empty}
    finally:
        if temporary is not None:
            try:temporary.unlink(missing_ok=True)
            except OSError as diagnostic_error:
                _logger.debug("Could not remove the temporary storage policy file (%s)", type(diagnostic_error).__name__)


def _pacer_storage_cleanup(root,components,*,force=False):
    """Optional installed-component housekeeping; never import game runners."""
    empty={'removed':0,'budget_exhausted':False}
    try:
        relative = 'pacer/backend/core/auto_trainer/pacer_storage.py'
        if community_installation(root):
            # Community bundles Pacer in the base. A migrated modules record is
            # intentionally empty, and cannot vouch for an old overlay either.
            _, name, manifest = installation(root)
            if (name != 'public-package-manifest.json' or manifest.get('edition') != 'community'
                    or manifest['product_id'] != 'umaa-public' or relative not in manifest['files']):
                return {**empty,'skipped':'not_installed'}
        elif 'pacer' not in components.state(root)['components']:
            return {**empty,'skipped':'not_installed'}
        import stat
        from importlib import util
        root=Path(root).resolve(strict=True)
        path=root/relative
        if not path.is_file():return {**empty,'skipped':'module_unavailable','errors':1}
        for part in (path,*path.parents):
            info=part.lstat()
            if stat.S_ISLNK(info.st_mode)or getattr(info,'st_file_attributes',0)&0x400:
                return {**empty,'skipped':'linked_storage_module','errors':1}
            if part==root:break
        if not path.resolve(strict=True).is_relative_to(root):
            return {**empty,'skipped':'linked_storage_module','errors':1}
        spec=util.spec_from_file_location('maauma_pacer_storage_housekeeping',path)
        module=util.module_from_spec(spec)
        # Use the checked source itself, never a pre-existing bytecode cache.
        exec(compile(path.read_bytes(),str(path),'exec'),module.__dict__)
        options={'max_seconds':2.0,'min_interval':0 if force else 3600}
        if getattr(module,'LOG_COMPRESSION_VERSION',0)==1:
            options.update(background_json=True,shared_backend=root/'backend')
        result=module.maintain(root/'pacer/backend',**options)
        if isinstance(result,dict):return result
    except Exception as diagnostic_error:
        _logger.debug("Pacer storage maintenance unavailable (%s)", type(diagnostic_error).__name__)
    return {**empty,'skipped':'maintenance_unavailable','errors':1}


def dispatch(root,value,*,progress=None):
    root=Path(root).resolve(strict=True)
    if not isinstance(value,dict):raise ServiceError('invalid_request')
    action=value.get('action')
    if community_installation(root):
        if action in ('inspect_public_attempt', 'archive_public_attempt'):
            from desktop.mfa_attempt_review import review
            return review(root, value)
        if action not in {'pacer_storage_policy','info','check_update_connectivity','configure','catalog',
                          'prepare_update','install','apply','rollback','migrate_local_settings'}:
            raise ServiceError('community_feature_unavailable')
        if action=='migrate_local_settings':
            from desktop.community_migration import migrate
            return migrate(root,value.get('source'),dry_run=value.get('dry_run',True))
    if action=='pacer_storage_policy':
        return pacer_storage_policy(root,value['retention_minutes']if'retention_minutes'in value else _POLICY_READ)
    if action=='info':
        from desktop import maauma_components as components
        force_maintenance=value.get('maintenance') is True
        value=info(root);value['cache_cleanup']=components.cleanup_staged_updates(root,max_seconds=30.0)
        value['pacer_cleanup']=_pacer_storage_cleanup(root,components,force=force_maintenance)
        value['pacer_storage_policy']=pacer_storage_policy(root)['pacer_storage_policy']
        return value
    if action=='check_update_connectivity':return diagnose(root)
    if action=='configure':return configure(root,value.get('base_url'),value.get('channel','preview'),value.get('download_source'),value.get('api_transport'))
    if action=='migrate_service_transport':return migrate_service_transport(root,value.get('base_url'))
    if action=='rollback_service_transport':return _transport_call(transport.rollback,root)
    if action=='activate':return activate(root,value.get('invite_code'),progress=progress)
    if action=='catalog':return catalog(root)
    if action=='license':return license_check(root,value.get('product_id','umaa-public'))
    from desktop import maauma_components as components
    if action=='prepare_update':
        cdk=value.get('mirrorchyan_cdk')
        if isinstance(cdk,str) and cdk.strip() and community_installation(root):
            return components.prepare(root,mode='update',progress=progress,mirrorchyan_cdk=cdk.strip(),
                                      mirrorchyan_prefer_full=value.get('mirrorchyan_prefer_full') is True,
                                      mirrorchyan_prefer_incremental=value.get('mirrorchyan_prefer_incremental') is True)
    if action in {'prepare_pacer','prepare_update'}:return components.prepare(root,mode='pacer' if action=='prepare_pacer' else 'update',progress=progress)
    if action=='install':return components.launch_install(root,value.get('ticket'),parent_pid=value.get('parent_pid'))
    if action=='apply':return components.apply_prepared(root,value.get('ticket'),parent_pid=value.get('parent_pid'))
    if action=='rollback':return components.rollback(root,value.get('ticket'),parent_pid=value.get('parent_pid'))
    raise ServiceError('invalid_action')
