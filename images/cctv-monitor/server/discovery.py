import socket, time, uuid, xml.etree.ElementTree as ET
from urllib.parse import urlsplit

def discover(seconds=4):
    message=f'''<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing" xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" xmlns:n="http://www.onvif.org/ver10/network/wsdl"><s:Header><a:MessageID>urn:uuid:{uuid.uuid4()}</a:MessageID><a:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</a:To><a:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</a:Action></s:Header><s:Body><d:Probe><d:Types>n:NetworkVideoTransmitter</d:Types></d:Probe></s:Body></s:Envelope>'''
    found={}
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
        s.settimeout(.4); s.sendto(message.encode(),('239.255.255.250',3702)); end=time.monotonic()+seconds
        while time.monotonic()<end:
            try: raw,addr=s.recvfrom(65535)
            except socket.timeout: continue
            try: root=ET.fromstring(raw)
            except ET.ParseError: continue
            for node in root.findall('.//{*}XAddrs'):
                for url in (node.text or '').split():
                    u=urlsplit(url)
                    if u.scheme in ('http','https') and u.hostname: found[url]=(u.hostname,url)
    return sorted(found.values())

def endpoints(c):
    u=urlsplit(c.get('onvif_url') or '')
    host=c.get('onvif_host') or u.hostname or urlsplit(c.get('url','')).hostname
    if not host: raise ValueError('ONVIF host belum diisi')
    port=c.get('onvif_port') or u.port
    if u.scheme == 'https': raise ValueError('HTTPS belum didukung oleh client ONVIF ini')
    if u.path and u.path != '/onvif/device_service': raise ValueError('Custom service path belum didukung')
    ports=[int(port)] if port else [80,8080,8000,8899]
    if any(not 1<=p<=65535 for p in ports): raise ValueError('Port ONVIF tidak valid')
    return host,ports

def connect(c, require_ptz=False):
    from onvif import ONVIFCamera
    from zeep.transports import Transport
    host,ports=endpoints(c); errors=[]
    for port in ports:
        stage='TCP'
        try:
            with socket.create_connection((host,port),timeout=2): pass
            stage='ONVIF device service'
            cam=ONVIFCamera(host,port,c.get('onvif_username') or c.get('username',''),c.get('onvif_password') or c.get('password',''),transport=Transport(timeout=5,operation_timeout=5))
            stage='Media GetProfiles'; media=cam.create_media_service(); profiles=media.GetProfiles()
            if not profiles: raise ValueError('Tidak ada media profile')
            if require_ptz:
                stage='PTZ profile'; profiles=[p for p in profiles if getattr(p,'PTZConfiguration',None)]
                if not profiles: raise ValueError('Tidak ada profil PTZ; periksa kemampuan dan konfigurasi kamera')
                stage='PTZ service'; cam.create_ptz_service()
            return cam,media,profiles
        except Exception as e:
            errors.append(f'{host}:{port} [{stage}] {type(e).__name__}: {e}')
    raise RuntimeError('\n'.join(errors))

def get_stream(c, recording=False):
    cam,media,profiles=connect(c)
    def pixels(p):
        res=getattr(getattr(p,'VideoEncoderConfiguration',None),'Resolution',None)
        return (getattr(res,'Width',0) or 0)*(getattr(res,'Height',0) or 0)
    profile=max(profiles,key=pixels) if recording else profiles[0]
    return media.GetStreamUri({'StreamSetup':{'Stream':'RTP-Unicast','Transport':{'Protocol':'RTSP'}},'ProfileToken':profile.token}).Uri
