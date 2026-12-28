"""Send only the explicitly confirmed career review supplied on stdin, once."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

LIMITS = {'title': 160, 'steps': 4000, 'actual': 4000, 'expected': 2000}
GUID = re.compile(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}')
MESSAGES = {
    'career_review_root_invalid': '未找到对应的本机安装目录，未提交复盘。',
    'career_review_invalid': '复盘内容或长度不符合要求，请重新预览。',
    'career_review_local_only': '本次会话仅提供本机查看。',
    'career_review_rate_limited': '反馈服务暂时限流，本次提交未确认。',
    'bug_feedback_too_large': '复盘文字超过服务大小限制，本次提交未确认。',
    'feedback_storage_unavailable': '反馈服务暂时无法保存复盘，本次提交未确认。',
    'invalid_response': '未收到有效的反馈单号，无法确认提交结果。',
    'career_review_unavailable': '未能确认复盘提交结果，请稍后再试。',
}


def failure(code, status=None):
    result = {'ok': False, 'code': code, 'message': MESSAGES[code],
              'submission_confirmed': False, 'automatic_retry': False}
    if status is not None:
        result['http_status'] = status
    return result


def http_failure(error):
    code = {413: 'bug_feedback_too_large', 429: 'career_review_rate_limited'}.get(error.code)
    if not code:
        try:
            reply = json.loads(error.read(8192))
            if isinstance(reply, dict) and reply.get('code') in ('bug_feedback_too_large', 'feedback_storage_unavailable'):
                code = reply['code']
        except (OSError, ValueError, TypeError, RecursionError):
            pass
    return failure(code or 'career_review_unavailable', error.code)


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError('duplicate field')
    return fields


def read_review(stream):
    # Even a fully escaped request at the UTF-16 limits fits in 64 KiB.
    raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError('request too long')
    value = json.loads(raw, object_pairs_hook=unique_fields)
    if (not isinstance(value, dict) or set(value) != {'action', 'submission_id', *LIMITS}
            or value['action'] != 'submit_career_review'
            or not isinstance(value['submission_id'], str) or not GUID.fullmatch(value['submission_id'])):
        raise ValueError('invalid review request')
    for key, limit in LIMITS.items():
        text = value[key]
        if not isinstance(text, str) or '\0' in text or len(text.encode('utf-16-le')) > 2 * limit:
            raise ValueError('invalid review text')
    if not value['title'].startswith('育成复盘') or not value['actual'].strip():
        raise ValueError('incomplete review')
    return {'submission_id': value['submission_id'], 'area': '育成复盘', 'contact': '',
            **{key: value[key] for key in LIMITS}}


def submit(root, stream):
    if root.name.casefold() == 'pacer':
        root = root.parent
    suite = root / 'maauma-suite.json'
    if BACKEND != root / 'pacer/backend' or not suite.is_file() or suite.resolve() != suite:
        return failure('career_review_root_invalid')
    if os.environ.get('MAAUMA_SESSION_CATALOG'):
        return failure('career_review_local_only')
    try:
        payload = read_review(stream)
    except (ValueError, RecursionError):
        return failure('career_review_invalid')

    from desktop.product_updates import backend_process_lease
    with backend_process_lease(root / 'pacer'):
        from desktop import recognition_failure_feedback as feedback

        version = feedback._read(suite).get('base_version')
        if not isinstance(version, str) or not feedback._VERSION.fullmatch(version):
            edition = root / 'maauma-edition.json'
            version = feedback._version(root, {}) if edition.resolve() == edition else 'unknown'
        payload['app_version'] = version
        body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        # This bounded text fits one ordinary request. Never enqueue it for retry.
        identifier = feedback._send(body, feedback.DEFAULT_ENDPOINT)
        if not isinstance(identifier, str) or not feedback._FEEDBACK_ID.fullmatch(identifier):
            return failure('invalid_response')
        return {'ok': True, 'feedback_id': identifier, 'submission_confirmed': True}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = submit(args.root.resolve(), sys.stdin)
    except HTTPError as error:
        result = http_failure(error)
    except Exception as error:
        result = failure('invalid_response' if str(error) == 'invalid_response' else 'career_review_unavailable')
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
