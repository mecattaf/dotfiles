import base64,hashlib,json,os,socket,struct,urllib.parse
class CDP:
 def __init__(self,url):
  u=urllib.parse.urlsplit(url);assert u.scheme=='ws' and u.hostname in ['127.0.0.1','localhost']
  self.s=socket.create_connection((u.hostname,u.port),timeout=10);self.buffer=b'';self.next_id=0
  key=base64.b64encode(os.urandom(16)).decode();path=u.path+('?' +u.query if u.query else '')
  request=f'GET {path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n'
  self.s.sendall(request.encode());raw=b''
  while b'\r\n\r\n' not in raw:raw+=self.s.recv(4096)
  header,self.buffer=raw.split(b'\r\n\r\n',1)
  assert header.startswith(b'HTTP/1.1 101'),header
  expected=base64.b64encode(hashlib.sha1((key+'258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest())
  assert expected in header
 def read(self,n):
  while len(self.buffer)<n:
   data=self.s.recv(max(n-len(self.buffer),4096))
   if not data:raise EOFError('CDP websocket closed')
   self.buffer+=data
  out,self.buffer=self.buffer[:n],self.buffer[n:];return out
 def send(self,data,opcode=1):
  mask=os.urandom(4);n=len(data);header=bytes([0x80|opcode])
  if n<126:header+=bytes([0x80|n])
  elif n<65536:header+=bytes([0x80|126])+struct.pack('!H',n)
  else:header+=bytes([0x80|127])+struct.pack('!Q',n)
  self.s.sendall(header+mask+bytes(x^mask[i%4] for i,x in enumerate(data)))
 def receive(self):
  chunks=[]
  while True:
   h=self.read(2);fin=h[0]&0x80;opcode=h[0]&15;n=h[1]&127;masked=h[1]&0x80
   if n==126:n=struct.unpack('!H',self.read(2))[0]
   elif n==127:n=struct.unpack('!Q',self.read(8))[0]
   assert n<64*1024*1024
   mask=self.read(4) if masked else None;data=self.read(n)
   if mask:data=bytes(x^mask[i%4] for i,x in enumerate(data))
   if opcode==9:self.send(data,10);continue
   if opcode==8:raise EOFError('CDP websocket close frame')
   if opcode in [0,1]:chunks.append(data)
   if fin and chunks:return json.loads(b''.join(chunks))
 def call(self,method,params=None):
  self.next_id+=1;ident=self.next_id
  self.send(json.dumps({'id':ident,'method':method,'params':params or {}}).encode())
  while True:
   value=self.receive()
   if value.get('id')==ident:
    if 'error' in value:raise RuntimeError(value['error'])
    return value.get('result',{})
 def close(self):self.s.close()
