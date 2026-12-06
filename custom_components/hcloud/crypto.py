import base64
import json
import re
import secrets
import zlib
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
KEY=re.compile('^[a-fA-F0-9]{64}$')
MAX_PLAIN=2*1024*1024
MAX_FRAME=3*1024*1024
COMPRESS_MIN=4*1024
class FrameCodec:
	def __init__(self,key):
		if not isinstance(key,str)or not KEY.fullmatch(key):raise ValueError('invalid_pairing_key')
		self.cipher=AESGCM(bytes.fromhex(key))
	def seal(self,topic,payload,*,compress=False):
		A=json.dumps(payload,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
		if len(A)>MAX_PLAIN:raise ValueError('message_too_large')
		B,C='hc-aesgcm-1',f"hcloud/e2ee/v1:{topic}"
		if compress and len(A)>=COMPRESS_MIN:
			D=zlib.compress(A,level=3)
			if len(D)*10<=len(A)*9:A=D;B='hc-aesgcm-zlib-1';C=f"hcloud/e2ee/v1:{B}:{topic}"
		E=secrets.token_bytes(12);F=self.cipher.encrypt(E,A,C.encode());return json.dumps({'encryption':B,'nonce':E.hex(),'data':base64.b64encode(F).decode()},separators=(',',':'))
	def open(self,topic,raw):
		if not isinstance(raw,(str,bytes))or len(raw)>MAX_FRAME:raise ValueError('invalid_frame')
		A=json.loads(raw)
		if not isinstance(A,dict)or A.get('encryption')!='hc-aesgcm-1'or not isinstance(A.get('nonce'),str)or not re.fullmatch('[a-f0-9]{24}',A['nonce'])or not isinstance(A.get('data'),str):raise ValueError('invalid_frame')
		try:
			B=self.cipher.decrypt(bytes.fromhex(A['nonce']),base64.b64decode(A['data'],validate=True),f"hcloud/e2ee/v1:{topic}".encode())
			if len(B)>MAX_PLAIN:raise ValueError('message_too_large')
			return json.loads(B)
		except Exception:raise ValueError('invalid_frame')from None
