import asyncio
from collections import deque
from functools import partial
import logging
import ssl
import uuid
import paho.mqtt.client as mqtt
_LOGGER=logging.getLogger(__name__)
class AnonymousTransport:
	def __init__(self,hass,host,port,topic,message,*,websocket_path=None):self.hass,self.host,self.port=hass,host,port;self.topic,self.message=topic,message;self.websocket_path=websocket_path;self.client=None;self.closed=False;self.subscribed=False;self.tasks=set()
	@property
	def connected(self):return not self.closed and self.subscribed and self.client is not None and self.client.is_connected()
	async def async_start(self):
		C=asyncio.get_running_loop();B=C.create_future();D=getattr(mqtt,'CallbackAPIVersion',None);E={'callback_api_version':D.VERSION2}if D else{};A=self.client=mqtt.Client(client_id=f"hc_ha_{uuid.uuid4().hex[:20]}",clean_session=True,protocol=mqtt.MQTTv311,transport='websockets'if self.websocket_path else'tcp',**E)
		if self.websocket_path:A.ws_set_options(path=self.websocket_path)
		F=self.topic.split('/')[2];A.username_pw_set(f"hcloud:{F}",'');A.max_queued_messages_set(32)
		if D:A.connect_timeout=8
		A.reconnect_delay_set(1,30);G=await self.hass.async_add_executor_job(ssl.create_default_context);A.tls_set_context(G)
		def subscribed(_client,_userdata,_mid,reasons,_properties=None):
			A=bool(reasons)and all(reason in(0,1,2)if isinstance(reason,int)else not reason.is_failure for reason in reasons);self.subscribed=A
			def finish():
				if B.done():return
				if A:B.set_result(None)
				else:B.set_exception(ConnectionError('anonymous_subscription_failed'))
			C.call_soon_threadsafe(finish)
		def connected(_client,_userdata,_flags,reason,_properties=None):
			self.subscribed=False;D=reason!=0 if isinstance(reason,int)else reason.is_failure
			if D:
				def fail():
					if not B.done():B.set_exception(ConnectionError('anonymous_connection_rejected'))
				C.call_soon_threadsafe(fail);return
			if not self.closed:A.subscribe(self.topic,qos=1)
		def disconnected(_client,_userdata,*_args):self.subscribed=False
		def received(_client,_userdata,msg):
			if self.closed or msg.retain or len(msg.payload)>32768:return
			topic,payload=msg.topic,bytes(msg.payload)
			def dispatch():
				if self.closed or len(self.tasks)>=32:return
				A=self.hass.async_create_task(self.message(topic,payload));self.tasks.add(A);A.add_done_callback(self.tasks.discard)
			C.call_soon_threadsafe(dispatch)
		A.on_connect,A.on_subscribe,A.on_message=connected,subscribed,received;A.on_disconnect=disconnected
		try:await self.hass.async_add_executor_job(partial(A.connect,self.host,self.port,30));A.loop_start();await asyncio.wait_for(B,timeout=12)
		except BaseException:await self.async_stop();raise
	async def publish(self,topic,payload,qos,retain):
		if self.closed or not self.client or not self.client.is_connected():raise ConnectionError('anonymous_broker_offline')
		A=self.client.publish(topic,payload,qos=qos,retain=retain)
		if A.rc!=mqtt.MQTT_ERR_SUCCESS:raise ConnectionError('anonymous_publish_failed')
		await self.hass.async_add_executor_job(partial(A.wait_for_publish,timeout=5))
		if not A.is_published():raise TimeoutError('anonymous_publish_timeout')
	async def async_stop(self):
		self.closed=True
		if self.client:self.client.disconnect();await self.hass.async_add_executor_job(self.client.loop_stop);self.client=None
		if self.tasks:await asyncio.gather(*self.tasks,return_exceptions=True)
class MqttOutbox:
	def __init__(self,make_transport,recovery_frames,initial_frame):self.make_transport=make_transport;self.recovery_frames=recovery_frames;self.initial_frame=initial_frame;self.transport=None;self.queue=deque();self.wakeup=asyncio.Event();self.repair=True;self.ready=False;self.retrying=False
	@property
	def status(self):
		if self.ready and self.transport and self.transport.connected:return'connected'
		return'retrying'if self.retrying or self.ready else'connecting'
	def enqueue(self,*frame):
		if len(self.queue)>=32:self.queue.clear();self.repair=True
		if not self.repair:self.queue.append(frame)
		self.wakeup.set()
	async def run(self):
		A=1
		while True:
			try:
				if self.transport is None:B=self.make_transport();await B.async_start();self.transport=B
				if self.initial_frame:await self.transport.publish(*self.initial_frame);self.initial_frame=None
				if self.repair:
					self.repair=False;self.queue.clear()
					for frame in self.recovery_frames():await self.transport.publish(*frame)
					self.ready=True;self.retrying=False;A=1
				if self.queue:await self.transport.publish(*self.queue.popleft())
				else:self.wakeup.clear();await self.wakeup.wait()
			except Exception:
				self.repair=True;self.ready=False;self.retrying=True;self.queue.clear()
				if A==1:_LOGGER.warning('HCloud MQTT unavailable; retrying while LAN is enabled')
				await asyncio.sleep(A);A=min(15,A*2)
	async def publish(self,*frame):
		if self.transport is None:raise ConnectionError('anonymous_broker_offline')
		if frame[0].endswith('/migration'):self.initial_frame=None
		await self.transport.publish(*frame)
	async def stop(self):
		if self.transport:await self.transport.async_stop();self.transport=None
