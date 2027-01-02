"""Build CasaOS legacy-v1 catalogue ZIP; do not bundle application code or data."""
import argparse
import re
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORE_VERSION = '1.0.2'
APPS = (
    ('SBI-Pallet', '3.6.4-store.1', 'docker-compose.yml', 'sbi-pallet-icon.png'),
    ('CCTV-Monitor', '2.3.5-store.1', 'CCTV-Monitor-Compose.yaml', 'cctv-monitor-icon.png'),
)

def build(dockerhub_user, repo, ref, output):
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{1,39}', dockerhub_user):
        raise ValueError('Isi username Docker Hub valid (huruf kecil).')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
        raise ValueError('Isi repository GitHub owner/name.')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', ref):
        raise ValueError('Gunakan SHA commit atau nama tag tanpa slash.')
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    folder = f'KUBIKOMID-AppStore-{STORE_VERSION}'
    target = output / 'KUBIKOMID-AppStore.zip'
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for app_id, tag, compose_name, icon_name in APPS:
            app_root = ROOT / 'Apps' / app_id
            template = (app_root / 'docker-compose.yml').read_text()
            icon_url = f'https://raw.githubusercontent.com/{repo}/{ref}/Apps/{app_id}/icon.png'
            rendered = template.replace('__DOCKERHUB_USER__', dockerhub_user).replace('__ICON_URL__', icon_url)
            rendered = rendered.replace('# SOURCE TEMPLATE: built by scripts/build_store.py before publishing catalogue.\n# Do not add this source archive directly to CasaOS.\n', '')
            if '__DOCKERHUB_USER__' in rendered or '__ICON_URL__' in rendered:
                raise ValueError(f'{app_id}: template belum selesai dirender.')
            (output / compose_name).write_text(rendered)
            shutil.copyfile(app_root / 'icon.png', output / icon_name)
            z.writestr(f'{folder}/Apps/{app_id}/docker-compose.yml', rendered)
            z.write(app_root / 'icon.png', f'{folder}/Apps/{app_id}/icon.png')
        z.writestr(f'{folder}/README.md', f'# KUBIKOMID App Store {STORE_VERSION}\nSBI Pallet Management 3.6.4-store.1.\nCCTV Monitoring Professional 2.3.5-store.1.\nhttps://github.com/{repo}\n')
    print(target, target.stat().st_size, 'bytes')
    return target

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--dockerhub-user', required=True)
    parser.add_argument('--repo', default='kub1komid/KUBIKOMID-AppStore')
    parser.add_argument('--ref', required=True)
    parser.add_argument('--output', type=Path, default=ROOT/'dist')
    a = parser.parse_args()
    build(a.dockerhub_user, a.repo, a.ref, a.output)
