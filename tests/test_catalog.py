import pathlib,sys,tempfile,zipfile,yaml
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from build_store import build
with tempfile.TemporaryDirectory() as td:
    zpath=build('testaccount','kub1komid/KUBIKOMID-AppStore','v1.0.2',pathlib.Path(td))
    with zipfile.ZipFile(zpath) as z:
        assert z.testzip() is None
        files=z.namelist()
        assert len(files)==5 and all('/Apps/' in s or s.endswith('/README.md') for s in files)
        assert all(not s.endswith(('.db','.py','.env')) for s in files)
        compose=next(s for s in files if s.endswith('/Apps/SBI-Pallet/docker-compose.yml'))
        text=z.read(compose).decode()
        assert '__' not in text
        cfg=yaml.safe_load(text)
        app=cfg['services']['app']
        assert app['image']=='docker.io/testaccount/sbi-pallet-management:3.6.4-store.1'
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
        cctv_path=next(s for s in files if s.endswith('/Apps/CCTV-Monitor/docker-compose.yml'))
        cctv=yaml.safe_load(z.read(cctv_path))
        service=cctv['services']['cctv']
        assert service['image']=='docker.io/testaccount/cctv-monitor:2.3.5-store.1'
        assert service['container_name']=='kubikomid-cctv-monitor'
        assert service['network_mode']=='host' and not service.get('ports')
        assert service['command'][service['command'].index('--port')+1]=='8093'
        assert service['user']=='1000:1000' and 'ALL' in service['cap_drop']
        assert service['environment']['CCTV_STORE']=='1'
        assert service['environment']['CCTV_ADMIN_PASSWORD']==service['environment']['CCTV_VIEWER_PASSWORD']==''
        assert service['environment']['CCTV_REQUIRE_MOUNT']=='1'
        assert service['volumes'][0]=='store_data:/data'
        assert service['volumes'][1]['target']=='/recordings'
        assert service['volumes'][1]['source']=='/DATA/Media/CCTV-Store'
        assert cctv['volumes']['store_data']['name']=='kubikomid_cctv_monitor_store_data'
        assert cctv['x-casaos']['port_map']=='8093'
        assert cctv['x-casaos']['main']=='cctv'
        assert set(cctv['x-casaos']['architectures'])=={'amd64','arm64'}
        assert cctv['x-casaos']['icon'].endswith('/Apps/CCTV-Monitor/icon.png')
        assert cfg['name']!=cctv['name'] and cfg['volumes']['store_data']['name']!=cctv['volumes']['store_data']['name']
        assert z.read(next(s for s in files if s.endswith('/Apps/CCTV-Monitor/icon.png'))).startswith(b'\x89PNG')
        assert (pathlib.Path(td)/'CCTV-Monitor-Compose.yaml').read_text()==z.read(cctv_path).decode()
        assert (pathlib.Path(td)/'docker-compose.yml').read_text()==text
print('PASS: rendered v1 catalogue, image reference, unique port/volume/project, blank credentials, no source/data in public catalogue.')

