"""Discover and verify Tesseract without changing PATH or database."""
import json,os,shutil,subprocess
from pathlib import Path
from functools import lru_cache
ROOT=Path(__file__).resolve().parent
CONFIG=ROOT/'ocr_runtime.json'
def _registry_paths():
    if os.name!='nt':return []
    import winreg
    paths=[]
    for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
        for view in (0,winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY):
            for key in (r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\tesseract.exe',r'SOFTWARE\Tesseract-OCR'):
                try:
                    with winreg.OpenKey(hive,key,0,winreg.KEY_READ|view) as k:
                        for name in ('','InstallDir','InstallLocation','Path'):
                            try:paths.append(winreg.QueryValueEx(k,name)[0])
                            except OSError:pass
                except OSError:pass
            try:
                with winreg.OpenKey(hive,r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall',0,winreg.KEY_READ|view) as base:
                    for i in range(winreg.QueryInfoKey(base)[0]):
                        try:
                            with winreg.OpenKey(base,winreg.EnumKey(base,i)) as entry:
                                display=winreg.QueryValueEx(entry,'DisplayName')[0]
                                if 'tesseract' in str(display).lower():
                                    paths.append(winreg.QueryValueEx(entry,'InstallLocation')[0])
                        except OSError:pass
            except OSError:pass
    return paths
def candidates():
    configs=[]
    try:configs.append(json.loads(CONFIG.read_text(encoding='utf-8')).get('tesseract'))
    except (OSError,ValueError,AttributeError):pass
    raw=[os.getenv('SBI_TESSERACT_PATH'),*configs,shutil.which('tesseract')]
    if os.name=='nt':
        for key in ('ProgramW6432','ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA','APPDATA'):
            if os.getenv(key):
                raw.extend([str(Path(os.environ[key])/'Tesseract-OCR'),str(Path(os.environ[key])/'Programs'/'Tesseract-OCR')])
        raw.extend(_registry_paths())
        raw.extend([str(ROOT/'tools'/'Tesseract-OCR'),str(ROOT/'Tesseract-OCR')])
    seen=set()
    for item in raw:
        if not isinstance(item,str) or not item.strip():continue
        p=Path(os.path.expandvars(item.strip().strip('"')))
        if p.is_dir():p=p/'tesseract.exe'
        key=str(p).lower() if os.name=='nt' else str(p)
        if key not in seen and p.is_file():
            seen.add(key);yield str(p.resolve())
def probe(path):
    """Require a runnable OCR executable with installed English recognition data."""
    try:
        result=subprocess.run([path,'--list-langs'],capture_output=True,timeout=8,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        output=(result.stdout+result.stderr).decode('utf-8','replace')
        if result.returncode:return False,'Tesseract tidak dapat dijalankan / tessdata bermasalah.'
        if not any(line.strip()=='eng' for line in output.splitlines()):return False,'Language data English (eng) belum terpasang.'
        return True,'OCR lokal siap'
    except (OSError,subprocess.TimeoutExpired):return False,'Tesseract tidak dapat dijalankan.'
@lru_cache(maxsize=1)
def resolve():
    try:import PIL
    except ImportError:return None,'Pillow belum terpasang. Jalankan INSTALL_OCR.bat.'
    last='Tesseract OCR belum ditemukan. Jalankan INSTALL_OCR.bat pada komputer server.'
    for path in candidates():
        ok,msg=probe(path)
        if ok:return path,msg
        last=msg+' Jalankan INSTALL_OCR.bat.'
    return None,last
def engine():
    return resolve()[0]
def availability():
    path,msg=resolve();return bool(path),msg
def remember(path):
    ok,msg=probe(path)
    if not ok:raise ValueError(msg)
    CONFIG.write_text(json.dumps({'tesseract':str(Path(path).resolve())},indent=2),encoding='utf-8')
    resolve.cache_clear()
