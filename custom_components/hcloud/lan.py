import asyncio
import json
import logging
import re
import secrets
from aiohttp import WSMsgType,web
from homeassistant.components.http import HomeAssistantView
from.bridge import CLIENT_ROUTE
from.lan_address import LAN_PATH,private_ipv4
from.settings import DOMAIN
NONCE=re.compile('[a-f0-9]{32}')
MAX_COMMAND=32768
MAX_PEERS=16
_LOGGER=logging.getLogger(__name__)
class LocalPeer:
	def __init__(self,socket,codec):self.socket,self.codec=socket,codec;self.queue=asyncio.Queue(maxsize=16);self.writer=None;self.commands=set();self.prefix=''
	def send(self,suffix,payload):
		if not self.prefix or self.socket.closed or self.writer is not None and self.writer.done():return
		try:self.queue.put_nowait((suffix,payload))
		except asyncio.QueueFull:self.writer.cancel()
	async def write(self):
		try:
			while True:suffix,payload=await self.queue.get();raw=self.codec.seal(f"{self.prefix}/{suffix}",payload);await asyncio.wait_for(self.socket.send_str(json.dumps([suffix,raw])),timeout=3)
		finally:await self.socket.close()
	def command_done(self,task):
		self.commands.discard(task)
		if not task.cancelled()and(A:=task.exception())is not None:_LOGGER.error('HCloud local command failed',exc_info=A)
class LocalHub:
	def __init__(self,bridge,mqtt_url):self.bridge=bridge;self.mqtt_url=mqtt_url;self.peers=set();self.closed=False
	@property
	def client_count(self):return 0 if self.closed else sum(bool(peer.prefix)and not peer.socket.closed for peer in self.peers)
	def publish(self,suffix,payload):
		if suffix in('snapshot','updates','availability','migration'):
			if suffix=='availability':payload={**payload,'mqtt_url':self.mqtt_url}
			for peer in self.peers:peer.send(suffix,payload)
	async def authenticate(self,peer):
		bridge,socket=self.bridge,peer.socket;C=secrets.token_hex(16);D=f"{bridge.base}/lan/{C}";await socket.send_str(json.dumps(['challenge',C]));E=await socket.receive()
		if E.type!=WSMsgType.TEXT:return None
		F=bridge.codec.open(f"{D}/auth",E.data);A,B=F.get('route'),F.get('nonce');G=CLIENT_ROUTE.fullmatch(A)if isinstance(A,str)else None
		if not G or G[1]not in bridge.clients or not isinstance(B,str)or not NONCE.fullmatch(B)or self.closed:return None
		H=f"{D}/{B}"
		async with bridge.lock:
			if self.closed:return None
			await bridge._broadcast_locked();peer.prefix=H;peer.send('welcome',{'snapshot':bridge._snapshot(),'availability':{**bridge.availability(),'mqtt_url':self.mqtt_url}});peer.writer=asyncio.create_task(peer.write())
		return H,f"{bridge.base}/command/{A}"
	async def accept(self,request):
		if self.closed or len(self.peers)>=MAX_PEERS:raise web.HTTPServiceUnavailable()
		socket=web.WebSocketResponse(heartbeat=15,timeout=2,max_msg_size=MAX_COMMAND)
		if not socket.can_prepare(request).ok:raise web.HTTPBadRequest()
		bridge=self.bridge;peer=LocalPeer(socket,bridge.codec);self.peers.add(peer)
		try:
			await socket.prepare(request)
			async with asyncio.timeout(3):A=await self.authenticate(peer)
			if not A:return socket
			C,D=A
			async for B in socket:
				if B.type!=WSMsgType.TEXT or len(peer.commands)>=8 or self.closed:break
				task=asyncio.create_task(bridge.handle(D,B.data,open_frame=lambda _topic,raw:bridge.codec.open(f"{C}/command",raw),reply=peer.send));peer.commands.add(task);task.add_done_callback(peer.command_done)
		except(ValueError,AttributeError,ConnectionError,TimeoutError):pass
		finally:
			self.peers.discard(peer)
			if peer.writer:peer.writer.cancel();await asyncio.gather(peer.writer,return_exceptions=True)
			if socket.prepared:await socket.close()
			if peer.commands:await asyncio.gather(*peer.commands,return_exceptions=True)
		return socket
	async def stop(self):self.closed=True;await asyncio.gather(*(peer.socket.close()for peer in tuple(self.peers)),return_exceptions=True)
class LocalView(HomeAssistantView):
	url=LAN_PATH;name='api:hcloud:lan';requires_auth=False
	def __init__(self,hass):self.hass=hass
	async def get(self,request):
		if not private_ipv4(request.remote):raise web.HTTPForbidden()
		A=next(iter(self.hass.data.get(DOMAIN,{}).values()),None)
		if not A or not A.lan or A.closing:raise web.HTTPNotFound()
		return await A.lan.accept(request)
