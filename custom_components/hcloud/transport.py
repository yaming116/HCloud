import asyncio
from collections import deque
from functools import partial
import logging
import ssl
import uuid
import paho.mqtt.client as mqtt
_LOGGER=logging.getLogger(__name__)
class AnonymousTransport:
	def __init__(self,hass,host,port,topic,message,*,websocket_path=None,on_resubscribed=None):self.hass,self.host,self.port=hass,host,port;self.topic,self.message=topic,message;self.websocket_path=websocket_path;self.client=None;self.closed=False;self.subscribed=False;self.on_resubscribed=on_resubscribed;self.subscription_timer=None;self.tasks=set()
	@property
	def connected(self):return not self.closed and self.subscribed and self.client is not None and self.client.is_connected()
	async def async_start(self):
		B=asyncio.get_running_loop();C=B.create_future();D=getattr(mqtt,'CallbackAPIVersion',None);E={'callback_api_version':D.VERSION2}if D else{};A=self.client=mqtt.Client(client_id=f"hc_ha_{uuid.uuid4().hex[:20]}",clean_session=True,protocol=mqtt.MQTTv311,transport='websockets'if self.websocket_path else'tcp',**E)
		if self.websocket_path:A.ws_set_options(path=self.websocket_path)
		F=self.topic.split('/')[2];A.username_pw_set(f"hcloud:{F}",'');A.max_queued_messages_set(32)
		if D:A.connect_timeout=8
		A.reconnect_delay_set(1,30);G=await self.hass.async_add_executor_job(ssl.create_default_context);A.tls_set_context(G)
		def subscribed(_client,_userdata,_mid,reasons,_properties=None):
			A=bool(reasons)and len(reasons)==1 and getattr(reasons[0],'value',reasons[0])==1;D=self.subscribed;self.subscribed=A
			def finish():
				if self.closed:return
				if C.done():
					if A and not D and self.on_resubscribed:self.on_resubscribed()
					return
				if A:C.set_result(None)
				else:C.set_exception(ConnectionError('anonymous_subscription_failed'))
			B.call_soon_threadsafe(finish)
		def retry_subscription():
			if self.closed or self.subscribed or not A.is_connected():return
			A.subscribe(self.topic,qos=1);self.subscription_timer=B.call_later(12,retry_subscription)
		def watch_subscription():
			if self.subscription_timer:self.subscription_timer.cancel()
			if not self.closed:self.subscription_timer=B.call_later(12,retry_subscription)
		def connected(_client,_userdata,_flags,reason,_properties=None):
			self.subscribed=False;D=reason!=0 if isinstance(reason,int)else reason.is_failure
			if D:
				def fail():
					if not C.done():C.set_exception(ConnectionError('anonymous_connection_rejected'))
				B.call_soon_threadsafe(fail);return
			if not self.closed:A.subscribe(self.topic,qos=1);B.call_soon_threadsafe(watch_subscription)
		def disconnected(_client,_userdata,*_args):self.subscribed=False
		def received(_client,_userdata,msg):
			if self.closed or msg.retain or len(msg.payload)>32768:return
			topic,payload=msg.topic,bytes(msg.payload)
			def dispatch():
				if self.closed or len(self.tasks)>=32:return
				A=self.hass.async_create_task(self.message(topic,payload));self.tasks.add(A);A.add_done_callback(self.tasks.discard)
			B.call_soon_threadsafe(dispatch)
		A.on_connect,A.on_subscribe,A.on_message=connected,subscribed,received;A.on_disconnect=disconnected
		try:await self.hass.async_add_executor_job(partial(A.connect,self.host,self.port,30));A.loop_start();await asyncio.wait_for(C,timeout=12)
		except BaseException:await self.async_stop();raise
	async def publish(self,topic,payload,qos,retain):
		if not self.connected:raise ConnectionError('anonymous_broker_offline')
		A=self.client.publish(topic,payload,qos=qos,retain=retain)
		if A.rc!=mqtt.MQTT_ERR_SUCCESS:raise ConnectionError('anonymous_publish_failed')
		await self.hass.async_add_executor_job(partial(A.wait_for_publish,timeout=5))
		if not A.is_published():raise TimeoutError('anonymous_publish_timeout')
	async def async_stop(self):
		self.closed=True
		if self.subscription_timer:self.subscription_timer.cancel()
		if self.client:self.client.disconnect();await self.hass.async_add_executor_job(self.client.loop_stop);self.client=None
		if self.tasks:await asyncio.gather(*self.tasks,return_exceptions=True)
class MqttOutbox:
	def __init__(self,make_transport,recovery_frames,initial_frame,*,allow_frame=None,changed=None):self.make_transport=make_transport;self.recovery_frames=recovery_frames;self.initial_frame=initial_frame;self.transport=None;self.queue=deque();self.wakeup=asyncio.Event();self.repair=True;self.ready=False;self.retrying=False;self.allow_frame=allow_frame or(lambda _frame:True);self.changed=changed or(lambda:None)
	def discard_state(self):self.queue=deque(frame for frame in self.queue if frame[0].split('/',3)[-1]not in('snapshot','updates'))
	def request_repair(self):self.ready=False;self.repair=True;self.wakeup.set()
	@property
	def status(self):
		if self.ready and self.transport and self.transport.connected:return'connected'
		return'retrying'if self.retrying or self.ready else'connecting'
	def enqueue(self,*frame):
		if not self.allow_frame(frame):return
		if frame[2]==0 and frame[0].split('/',3)[-1]=='availability':self.queue=deque(A for A in self.queue if A[0]!=frame[0]or A[2]!=0)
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
					for frame in self.recovery_frames():
						if self.allow_frame(frame):await self.transport.publish(*frame)
					self.ready=not self.repair;self.retrying=False;A=1;self.changed()
				if self.queue:
					frame=self.queue.popleft()
					if self.allow_frame(frame):await self.transport.publish(*frame)
				elif not self.repair:self.wakeup.clear();await self.wakeup.wait()
			except Exception:
				self.repair=True;self.ready=False;self.retrying=True;self.queue.clear();self.changed()
				if A==1:_LOGGER.warning('HCloud MQTT unavailable; retrying while LAN is enabled')
				await asyncio.sleep(A);A=min(15,A*2)
	async def publish(self,*frame):
		if self.transport is None:raise ConnectionError('anonymous_broker_offline')
		if self.initial_frame and frame[0]==self.initial_frame[0]:self.initial_frame=None
		await self.transport.publish(*frame)
	async def stop(self):
		if self.transport:await self.transport.async_stop();self.transport=None
