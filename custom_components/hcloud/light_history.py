from collections import deque
from inspect import signature
from time import time
from homeassistant.helpers.storage import Store
from.history import HISTORY_RANGES,LIGHT_FIELDS,numeric_value
STORAGE_KEY='hcloud.light_history'
MAX_AGE=max(HISTORY_RANGES)*3600
MAX_SAMPLES=512
def light_reading(state):
	if state is None:return'unavailable',{}
	A=state.state if state.state in('on','off','unknown','unavailable')else'unknown';return A,{B:C for B in LIGHT_FIELDS if A=='on'and(C:=numeric_value(state.attributes.get(B)))is not None}
class LightHistory:
	def __init__(self,hass):self.hass=hass;A={'serialize_in_event_loop':False}if'serialize_in_event_loop'in signature(Store).parameters else{};self.store=Store(hass,1,STORAGE_KEY,private=True,**A);self.rows={};self.allowed=set();self.dirty=False
	async def load(self):
		B=await self.store.async_load()or{}
		for(entity_id,C)in B.get('rows',{}).items():
			A=self.rows[entity_id]=deque(C,maxlen=MAX_SAMPLES)
			if A and A[-1][1]is not None:A.append((max(B['saved_at'],A[-1][0]+.001),None,{},True));self.dirty=True
	def sync(self,candidates):
		B={A['entity_id']:A['attributes']for A in candidates if A['entity_id'].startswith('light.')};A=set(B);now=time()
		for entity_id in self.rows.keys()-A:self.rows.pop(entity_id);self.dirty=True
		for entity_id in A-self.allowed:
			C=B[entity_id]
			if entity_id in self.rows or LIGHT_FIELDS.intersection(C)or any(A not in('onoff','unknown')for A in C.get('supported_color_modes')or()):self._append(entity_id,now,light_reading(self.hass.states.get(entity_id)),baseline=True)
		self.allowed=A
	def record(self,entity_id,old,new):
		if entity_id not in self.allowed:return
		reading=light_reading(new)
		if(entity_id in self.rows or reading[1])and reading!=light_reading(old):self._append(entity_id,new.last_updated.timestamp()if new else time(),reading)
	def _append(self,entity_id,at,reading,*,baseline=False):
		A=self.rows.setdefault(entity_id,deque(maxlen=MAX_SAMPLES))
		if A and at<A[-1][0]:return
		A.append((at,*reading,baseline));self.dirty=True
	def samples(self,entity_ids,end):return{entity_id:tuple(A for A in self.rows[entity_id]if A[0]<(end+1)/1000)for entity_id in entity_ids if entity_id in self.allowed and entity_id in self.rows}
	def _snapshot(self,now):return{'saved_at':now,'rows':{entity_id:list(A)for(entity_id,A)in self.rows.items()}}
	def _prune(self,now):
		for A in self.rows.values():
			while len(A)>1 and A[1][0]<now-MAX_AGE:A.popleft();self.dirty=True
	def schedule_save(self):
		now=time();self._prune(now)
		if self.dirty:A=self._snapshot(now);self.store.async_delay_save(lambda:A,2);self.dirty=False
	async def stop(self):
		now=time()
		for entity_id in self.allowed&self.rows.keys():self._append(entity_id,now,(None,{}),baseline=True)
		self._prune(now)
		if self.dirty:await self.store.async_save(self._snapshot(now))
