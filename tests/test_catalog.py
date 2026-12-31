import pathlib,sys,tempfile,zipfile,yaml
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from build_store import build
with tempfile.TemporaryDirectory() as td:
    zpath=build('testaccount','kub1komid/KUBIKOMID-AppStore','v1.0.0',pathlib.Path(td))
    with zipfile.ZipFile(zpath) as z:
        assert z.testzip() is None
        files=z.namelist()
        assert len(files)==3 and all('/Apps/' in s or s.endswith('/README.md') for s in files)
        assert all(not s.endswith(('.db','.py','.env')) for s in files)
        compose=[s for s in files if s.endswith('docker-compose.yml')][0]
        text=z.read(compose).decode()
        assert '__' not in text
        cfg=yaml.safe_load(text)
        app=cfg['services']['app']
        assert app['image']=='docker.io/testaccount/sbi-pallet-management:3.6.3-store.1'
        assert app['container_name']=='kubikomid-sbi-pallet'
        assert app['ports'][0]['published']=='8182'
        assert app['ports'][0]['target']==8082
        assert cfg['x-casaos']['port_map']=='8182'
        assert cfg['x-casaos']['main']=='app'
        assert cfg['volumes']['store_data']['name']=='kubikomid_sbi_pallet_store_data'
        assert app['environment']['SBI_WA_ACCESS_TOKEN']==''
        assert app['user']=='10001:10001' and 'ALL' in app['cap_drop']
        assert app['environment']['SBI_STORE']=='1'
        assert not cfg['volumes']['store_data'].get('external',False)
        assert cfg['x-casaos']['icon'].startswith('https://raw.githubusercontent.com/')
        assert 'amd64' in cfg['x-casaos']['architectures'] and 'arm64' in cfg['x-casaos']['architectures']
print('PASS: rendered v1 catalogue, image reference, unique port/volume/project, blank credentials, no source/data in public catalogue.')
