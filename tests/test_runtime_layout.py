"""Regression checks for the release layout; no installed interpreter required."""
from hashlib import sha256
from pathlib import Path
import runpy
import pytest

build = runpy.run_path(str(Path(__file__).resolve().parents[1]/'scripts/build.py'))
layout = build['runtime_layout']
wire = build['wire_shared_runtime']
SITE = build['_SITE']
PACER = build['_PACER_SITE']
NATIVE = build['_NATIVE']
ART = build['_ART']
BRIDGE = build['_BRIDGE']


def items():
    out={}
    def add(name):
        out[name]={'sha256':sha256(Path(name).name.encode()).hexdigest(),'size_bytes':12}
    for base in ('',BRIDGE):
        add(base+ART+'catalog.json')
        add(base+ART+'art/123.png')
    for base in ('','pacer/'):
        for part in ('runtime/python.exe','runtime/python311._pth','backend/core/__init__.py','ocr/tesseract.exe'):
            add(base+part)
    for base in (SITE,PACER):
        for part in ('numpy/lib.py','maa/__init__.py','maa/bin/MaaFramework.dll','maa/bin/DirectML.dll',
                     'maa/bin/plugins/Demo.dll','onnxruntime/capi/onnxruntime.dll','cv2/__init__.py'):
            add(base+part)
        for name,h in build['_CV2'].items():
            if '4100' in name and base==SITE:
                continue
            add(base+'cv2/'+name)
            out[base+'cv2/'+name]['sha256']=h
    add(PACER+'requests/__init__.py')
    add(NATIVE+'MaaFramework.dll')
    add(NATIVE+'DirectML.dll')
    return out


def test_shared_files_and_private_roots():
    src=items()
    assert set(layout(src,'original'))==set(src)
    a,b=(layout(src,n) for n in ('shared-python','shared-native'))
    for selected in (a,b):
        for n in ('runtime/python.exe','runtime/python311._pth','backend/core/__init__.py','ocr/tesseract.exe'):
            assert selected[n]==n and selected['pacer/'+n]=='pacer/'+n
        assert PACER+'requests/__init__.py' in selected
        assert SITE+'numpy/lib.py' in selected and PACER+'numpy/lib.py' not in selected
        assert ART+'art/123.png' in selected and BRIDGE+ART+'art/123.png' not in selected
    assert PACER+'cv2/cv2.pyd' in a and PACER+'onnxruntime/capi/onnxruntime.dll' in a
    assert not any('/maa/bin/' in n or 'ffmpeg4130' in n for n in b.values())
    assert SITE+'cv2/opencv_videoio_ffmpeg4100_64.dll' in b.values()
    assert NATIVE+'plugins/Demo.dll' in b.values()
    assert SITE+'onnxruntime/capi/onnxruntime.dll' in b and NATIVE+'DirectML.dll' in b


@pytest.mark.parametrize('bad', [
    PACER+'numpy/lib.py', PACER+'cv2/cv2.pyd', PACER+'cv2/opencv_videoio_ffmpeg4100_64.dll',
    NATIVE+'DirectML.dll', BRIDGE+ART+'art/123.png', SITE+'maa/bin/MaaFramework.dll',
])
def test_different_bytes_cannot_be_deduplicated(bad):
    src=items()
    src[bad]['sha256']='0'*64
    with pytest.raises(ValueError):layout(src,'shared-native')


def test_consistent_but_unverified_opencv_is_not_stripped():
    src=items()
    for prefix in (SITE,PACER):src[prefix+'cv2/cv2.pyd']['sha256']='b'*64
    with pytest.raises(ValueError,match='abi_review'):layout(src,'shared-native')


def test_paths_and_existing_bootstrap(tmp_path):
    pacer=tmp_path/'pacer/runtime'
    pacer.mkdir(parents=True)
    (tmp_path/'runtime').mkdir()
    (pacer/'sitecustomize.py').write_text('original = True\n',encoding='utf8')
    pth=pacer/'python311._pth'
    pth.write_bytes(b'python311.zip\n.\nLib/site-packages\n../backend\nimport site\n')
    wire(tmp_path,'shared-native')
    assert pth.read_text().splitlines()[2:5]==['Lib/site-packages','../../runtime/Lib/site-packages','../backend']
    assert (pacer/'sitecustomize.py').read_text().endswith('original = True\n')
    assert (tmp_path/'runtime/sitecustomize.py').is_file()
    with pytest.raises(ValueError):wire(tmp_path,'shared-native')