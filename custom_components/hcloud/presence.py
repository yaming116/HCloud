import copy
import re
import time
import uuid
FEATURE=re.compile('[a-z][a-z0-9_]{0,47}')
GENERATION=re.compile('[a-zA-Z0-9_-]{8,96}')
SERVER_CAPABILITIES={'viewing_lease':1,'lease_challenge':1,'client_capabilities':1,'state_delta':1,'weather_forecast':1,'device_history':1,'device_activity':1,'location_history':1}
LEASE_SECONDS=90
RENEW_SECONDS=30
PROBE_SECONDS=60
MAX_CLIENTS=64
MAX_SAFE_INTEGER=9007199254740991
def request_order(request):
	A=request.get('issued_at');B=request.get('sequence',0)
	if type(A)is not int or not 0<=A<=MAX_SAFE_INTEGER or type(B)is not int or not(1 if'sequence'in request else 0)<=B<=MAX_SAFE_INTEGER:raise ValueError('invalid_view_order')
	return A,B
def client_info(value):
	if not isinstance(value,dict)or type(value.get('protocol'))is not int or value['protocol']!=1:raise ValueError('invalid_client_capabilities')
	A=value.get('capabilities')
	if not isinstance(A,dict)or len(A)>48:raise ValueError('invalid_client_capabilities')
	if any(not isinstance(A,str)or not FEATURE.fullmatch(A)or type(B)is not int or not 1<=B<=65535 for(A,B)in A.items()):raise ValueError('invalid_client_capabilities')
	C={'protocol':1,'capabilities':dict(A)}
	for D in('app_version','build_id'):
		B=value.get(D,'')
		if not isinstance(B,str)or len(B)>96 or any(ord(A)<32 for A in B):raise ValueError('invalid_client_capabilities')
		C[D]=B
	return C
class ViewingPresence:
	def __init__(self,*,clock=time.monotonic,changed=None):self.clock=clock;self.changed=changed or(lambda:None);self.records={};self.legacy=set()
	def _notify(self):self.changed()
	def _check_legacy_capacity(self,route):
		if route not in self.legacy and len(self.legacy)>=MAX_CLIENTS:raise ValueError('too_many_viewers')
	def register(self,route,wire,request):
		C=request.get('client_info')
		if'client_info'not in request:
			if wire=='mqtt':self._check_legacy_capacity(route);self.legacy.add(route);self._notify()
			return None
		C=client_info(C);D=request.get('view_generation')
		if not isinstance(D,str)or not GENERATION.fullmatch(D):raise ValueError('invalid_view_generation')
		F=request_order(request);G={A:min(B,SERVER_CAPABILITIES[A])for(A,B)in C['capabilities'].items()if A in SERVER_CAPABILITIES};H=route,wire;A=self.records.get(H)
		if A and F<=A['order']:raise ValueError('stale_view_request')
		E=G.get('viewing_lease')==1
		if wire=='mqtt'and not E:self._check_legacy_capacity(route)
		if A is None and len(self.records)>=MAX_CLIENTS:
			I=next((A for(A,B)in self.records.items()if B['deadline']<=self.clock()),None)
			if I is None:raise ValueError('too_many_viewers')
			self.records.pop(I)
		if wire=='mqtt':
			if E:self.legacy.discard(route)
			else:self.legacy.add(route)
		B=self.clock();J=A and A['generation']==D and A['deadline']>B;record={'info':C,'negotiated':G,'generation':D,'order':F,'lease_id':A['lease_id']if J else uuid.uuid4().hex,'challenge':uuid.uuid4().hex,'deadline':B+LEASE_SECONDS if E else B,'seen':B,'probed':False,'window':B,'requests':0};self.records[H]=record;self._notify();return self._view(record)if E else None
	def _view(self,record,status='active'):return{'status':status,'lease_id':record['lease_id'],'generation':record['generation'],'challenge':record['challenge'],'expires_in':max(0,int((record['deadline']-self.clock())*1000)),'renew_after':RENEW_SECONDS*1000}
	def update(self,route,wire,request,*,leave=False):
		record=self.records.get((route,wire))
		if not record or record['deadline']<=self.clock()or request.get('lease_id')!=record['lease_id']or request.get('view_generation')!=record['generation']:raise ValueError('view_expired')
		B=request_order(request)
		if B<=record['order']:raise ValueError('stale_view_request')
		A=self.clock()
		if A-record['window']>=1:record.update(window=A,requests=0)
		record['requests']+=1
		if record['requests']>6:raise ValueError('rate_limited')
		record['order']=B
		if leave:record['deadline']=self.clock();self._notify();return{'status':'closed'}
		if request.get('challenge')!=record['challenge']:return self._view(record,'verify')
		A=self.clock();record.update(deadline=A+LEASE_SECONDS,seen=A,probed=False,challenge=uuid.uuid4().hex);self._notify();return self._view(record)
	@property
	def cloud_active(self):A=self.clock();return sum(wire=='mqtt'and B['deadline']>A for((C,wire),B)in self.records.items())
	@property
	def cloud_streaming(self):return bool(self.legacy)or self.cloud_active>0
	def probes(self):
		A=self.clock()
		for((route,wire),record)in tuple(self.records.items()):
			if wire=='mqtt'and A<record['deadline']and A-record['seen']>=PROBE_SECONDS and not record['probed']and record['negotiated'].get('lease_challenge')==1:record.update(probed=True,challenge=uuid.uuid4().hex);yield(route,{'op':'view_probe',**self._view(record)})
	def profiles(self):B=self.clock();return[{'client':route,'transport':wire,**copy.deepcopy(A['info']),'negotiated':dict(A['negotiated']),'active':A['deadline']>B}for((route,wire),A)in sorted(self.records.items())]
	def forget(self,route,wire):
		record=self.records.get((route,wire))
		if record:record['deadline']=self.clock();self._notify()
