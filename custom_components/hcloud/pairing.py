from datetime import timedelta
from io import BytesIO
import json
import secrets
import time
from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.components.http.auth import async_sign_path
import qrcode
from qrcode.image.pil import PilImage
from.settings import normalize_settings
from.lan_address import lan_endpoint
STORE='hcloud_pairing'
TTL=600
def binding_payload(settings,client_id,now=None,*,endpoint=''):
	if settings['transport_mode']!='anonymous'or client_id not in settings['clients']:raise ValueError('pairing_not_available')
	now=int(time.time()*1000)if now is None else now;return{'type':'hcloud-pairing','version':1,'homeName':settings['name'],'instance':settings['instance_id'],'authMode':'anonymous','url':settings['client_url'],'username':client_id,'pairingKey':settings['pairing_key'],'issuedAt':now,'expiresAt':now+TTL*1000,**({'lanUrl':endpoint}if endpoint else{})}
def qr_png(payload):A=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,box_size=6,border=4);A.add_data(json.dumps(payload,ensure_ascii=False,separators=(',',':')));A.make(fit=True);C=A.make_image(image_factory=PilImage);B=BytesIO();C.save(B);return B.getvalue()
async def async_pairing_url(hass,entry,client_id):
	settings=normalize_settings({**entry.data,**entry.options});payload=binding_payload(settings,client_id,endpoint=lan_endpoint(hass,settings));C=await hass.async_add_executor_job(qr_png,payload);A=hass.data.setdefault(STORE,{});now=time.time()
	for(token,B)in list(A.items()):
		if B['expires']<=now or B['entry_id']==entry.entry_id:A.pop(token)
	while len(A)>=16:A.pop(next(iter(A)))
	token=secrets.token_hex(24);A[token]={'expires':now+TTL,'entry_id':entry.entry_id,'settings':settings,'png':C};return async_sign_path(hass,f"/api/hcloud/pairing/{token}",timedelta(seconds=TTL))
class PairingView(HomeAssistantView):
	url='/api/hcloud/pairing/{token}';name='api:hcloud:pairing';requires_auth=True
	def __init__(self,hass):self.hass=hass
	async def get(self,request,token):
		B=self.hass.data.get(STORE,{});A=B.get(token)
		if A is None:raise web.HTTPNotFound()
		entry=self.hass.config_entries.async_get_entry(A['entry_id'])
		if A['expires']<=time.time()or entry is None or normalize_settings({**entry.data,**entry.options})!=A['settings']:B.pop(token,None);raise web.HTTPNotFound()
		return web.Response(body=A['png'],content_type='image/png',headers={'Cache-Control':'no-store, private','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff'})
