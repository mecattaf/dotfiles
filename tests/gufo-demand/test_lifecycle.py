"""Exercise the real supervisor against disposable text/audio HTTP backends."""
import concurrent.futures
from email import policy
from email.parser import BytesParser
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import wave
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def backend(port, marker, model):
    with open(marker, 'a') as f:
        f.write(model + '\n')
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({'status': 'ready', 'data': [{'id': model}]}).encode())
        def do_POST(self):
            body = self.rfile.read(int(self.headers['Content-Length']))
            content_type = self.headers.get('Content-Type', '')
            if content_type.startswith('multipart/form-data;'):
                result = {'model': model, 'body_sha256': hashlib.sha256(body).hexdigest(),
                          'bytes': len(body), 'content_type': content_type}
                if self.headers.get('X-Test-Inspect'):
                    message = BytesParser(policy=policy.default).parsebytes(
                        ('Content-Type: ' + content_type + '\r\n\r\n').encode() + body)
                    fields, files = {}, {}
                    for part in message.iter_parts():
                        name = part.get_param('name', header='content-disposition')
                        data = part.get_payload(decode=True)
                        if part.get_filename():
                            files[name] = hashlib.sha256(data).hexdigest()
                        else:
                            fields.setdefault(name, []).append(data.decode())
                    result.update(fields=fields, files=files)
                if self.headers.get('X-Test-Hold'):
                    Path(marker + '.upload-ready').write_text(result['body_sha256'])
                    deadline = time.monotonic() + 10
                    while (not Path(marker + '.upload-release').exists()
                           and time.monotonic() < deadline):
                        time.sleep(0.05)
                self.send_response(int(self.headers.get('X-Test-Status', '200')))
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                try:
                    self.wfile.write(json.dumps(result).encode())
                except (BrokenPipeError, ConnectionResetError):
                    if not self.headers.get('X-Test-Hold'):
                        raise
                return
            data = json.loads(body)
            self.send_response(200)
            if data.get('stream'):
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                for i in range(4):
                    self.wfile.write(f'data: {i}\n\n'.encode())
                    self.wfile.flush()
                    time.sleep(0.8)
                self.wfile.write(b'data: [DONE]\n\n')
            else:
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({'model': model, 'choices': [{'message': {'content': 'ok'}}]}).encode())
    ThreadingHTTPServer(('127.0.0.1', int(port)), Handler).serve_forever()


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.marker = self.root / 'starts'
        self.proxy_tmp = self.root / 'proxy-tmp'
        self.proxy_tmp.mkdir()
        self.port = free_port()
        config = {'healthCheckTimeout': 15, 'logToStdout': 'both', 'captureBuffer': 0,
                  'performance': {'disabled': True}, 'startPort': free_port(), 'models': {}}
        for model in ['text-a', 'text-b', 'audio', 'nemotron-3.5-transcribe', 'audio-rewrite']:
            import shlex
            config['models'][model] = {
                'cmd': shlex.join([sys.executable, __file__, '--backend', '${PORT}', str(self.marker), model]),
                'checkEndpoint': '/ready', 'ttl': 1}
        config['models']['audio-rewrite']['useModelName'] = 'native-audio'
        (self.root / 'config.json').write_text(json.dumps(config))
        self.log = (self.root / 'log').open('w+')
        self.proc = subprocess.Popen([os.environ['LLAMA_SWAP'], '-config', str(self.root / 'config.json'),
                                      '-listen', f'127.0.0.1:{self.port}'], stdout=self.log, stderr=self.log,
                                     env={**os.environ, 'TMPDIR': str(self.proxy_tmp)})
        self.wait(lambda: self.get('/health') == b'OK')

    def tearDown(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.log.close()
        self.tmp.cleanup()

    def get(self, path):
        with urlopen(f'http://127.0.0.1:{self.port}{path}', timeout=8) as response:
            return response.read()

    def wait(self, predicate):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                if predicate():
                    return
            except (URLError, ConnectionError, TimeoutError):
                pass
            if self.proc.poll() is not None:
                self.log.seek(0)
                self.fail(self.log.read())
            time.sleep(0.1)
        self.fail('condition timed out')

    def request(self, model='text-a', stream=False, path='/v1/chat/completions'):
        data = json.dumps({'model': model, 'messages': [{'role': 'user', 'content': 'test'}],
                           'stream': stream, 'input': 'test'}).encode()
        return urlopen(Request(f'http://127.0.0.1:{self.port}{path}', data=data,
                               headers={'Content-Type': 'application/json'}), timeout=10)

    def running(self):
        return json.loads(self.get('/running'))['running']

    def large_upload(self, model='nemotron-3.5-transcribe'):
        # A file above ParseMultipartForm's 32 MiB memory threshold must spill.
        payload = b'\xa5' * (32 * 1024 * 1024 + 65536)
        boundary = 'gufo-native-large-upload'
        fields = [('model', model), ('response_format', 'verbose_json'),
                  ('timestamp_granularities[]', 'segment'), ('timestamp_granularities[]', 'word')]
        body = b''.join(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
            for key, value in fields)
        body += (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                 'filename="recording.wav"\r\nContent-Type: audio/wav\r\n\r\n').encode()
        body += payload + f'\r\n--{boundary}--\r\n'.encode()
        return payload, body, f'multipart/form-data; boundary={boundary}'

    def post_upload(self, body, content_type, **headers):
        return urlopen(Request(f'http://127.0.0.1:{self.port}/v1/audio/transcriptions', data=body,
                               headers={'Content-Type': content_type, **headers}), timeout=15)

    def wait_upload_cleanup(self):
        self.wait(lambda: not list(self.proxy_tmp.glob('multipart-*')))

    def test_monitoring_does_not_load_or_keep_models_alive(self):
        for _ in range(3):
            self.get('/health'); self.get('/v1/models'); self.running()
        self.assertFalse(self.marker.exists())
        with self.request() as response:
            self.assertEqual(json.load(response)['model'], 'text-a')
        def sleeping():
            self.get('/health'); self.get('/v1/models')
            return not self.running()
        self.wait(sleeping)
        with self.request() as response:
            self.assertEqual(json.load(response)['model'], 'text-a')
        self.assertEqual(self.marker.read_text().splitlines(), ['text-a', 'text-a'])

    def test_stream_outlives_ttl_without_being_unloaded(self):
        with self.request(stream=True) as response:
            self.assertEqual(response.readline(), b'data: 0\n')
            self.assertTrue(self.running())
            remaining = response.read()
            self.assertIn(b'data: 3', remaining)
            self.assertIn(b'[DONE]', remaining)
        self.assertEqual(self.marker.read_text().splitlines(), ['text-a'])
        self.wait(lambda: not self.running())

    def test_model_and_modality_switching(self):
        for model, path in [('text-a', '/v1/chat/completions'), ('text-b', '/v1/responses'),
                            ('audio', '/v1/audio/speech')]:
            with self.request(model, path=path) as response:
                self.assertEqual(json.load(response)['model'], model)
            self.assertEqual([row['model'] for row in self.running()], [model])
        self.assertEqual(self.marker.read_text().splitlines(), ['text-a', 'text-b', 'audio'])

    def test_concurrent_cold_requests_start_one_backend(self):
        def call():
            with self.request() as response:
                return json.load(response)['model']
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            self.assertEqual(list(pool.map(lambda _: call(), range(2))), ['text-a', 'text-a'])
        self.assertEqual(self.marker.read_text().splitlines(), ['text-a'])

    def test_speech_multipart_with_matching_model_preserves_uploaded_bytes(self):
        # This route intentionally omits useModelName, as the native speech
        # module does: the proxy must forward the original multipart upload.
        model = 'nemotron-3.5-transcribe'
        audio = io.BytesIO()
        with wave.open(audio, 'wb') as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            wav.writeframes(bytes(range(256)) * 2)
        boundary = 'gufo-native-speech-upload'
        fields = [('model', model), ('response_format', 'verbose_json'),
                  ('timestamp_granularities[]', 'segment'),
                  ('timestamp_granularities[]', 'word')]
        body = b''.join(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
            for key, value in fields)
        body += (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                 'filename="recording.wav"\r\nContent-Type: audio/wav\r\n\r\n').encode()
        body += audio.getvalue() + f'\r\n--{boundary}--\r\n'.encode()
        content_type = f'multipart/form-data; boundary={boundary}'
        request = Request(f'http://127.0.0.1:{self.port}/v1/audio/transcriptions', data=body,
                          headers={'Content-Type': content_type})
        with urlopen(request, timeout=10) as response:
            result = json.load(response)
        self.assertEqual(result, {'model': model, 'body_sha256': hashlib.sha256(body).hexdigest(),
                                  'bytes': len(body), 'content_type': content_type})
        self.assertEqual(self.marker.read_text().splitlines(), [model])

    def test_switch_waits_for_an_active_stream(self):
        with self.request(stream=True) as response:
            self.assertEqual(response.readline(), b'data: 0\n')
            def switch():
                with self.request('text-b') as other:
                    return json.load(other)['model']
            with concurrent.futures.ThreadPoolExecutor(1) as pool:
                future = pool.submit(switch)
                self.assertIn(b'[DONE]', response.read())
                self.assertEqual(future.result(timeout=10), 'text-b')

    def test_large_multipart_preserves_body_and_cleans_spill_after_response(self):
        _, body, content_type = self.large_upload()
        with self.post_upload(body, content_type) as response:
            result = json.load(response)
        self.assertEqual(result['body_sha256'], hashlib.sha256(body).hexdigest())
        self.assertEqual(result['bytes'], len(body))
        self.assertEqual(result['content_type'], content_type)
        self.wait_upload_cleanup()

    def test_large_multipart_rewrite_preserves_file_and_cleans_captured_form(self):
        payload, body, content_type = self.large_upload('audio-rewrite')
        with self.post_upload(body, content_type, **{'X-Test-Inspect': '1'}) as response:
            result = json.load(response)
        self.assertEqual(result['fields']['model'], ['native-audio'])
        self.assertEqual(result['fields']['timestamp_granularities[]'], ['segment', 'word'])
        self.assertEqual(result['files']['file'], hashlib.sha256(payload).hexdigest())
        self.wait_upload_cleanup()

    def test_large_multipart_cleans_spill_on_backend_and_routing_errors(self):
        _, body, content_type = self.large_upload()
        with self.assertRaises(HTTPError) as raised:
            self.post_upload(body, content_type, **{'X-Test-Status': '503'})
        self.assertEqual(raised.exception.code, 503)
        raised.exception.close()
        self.wait_upload_cleanup()
        _, body, content_type = self.large_upload('')
        with self.assertRaises(HTTPError) as raised:
            self.post_upload(body, content_type)
        self.assertEqual(raised.exception.code, 404)
        raised.exception.close()
        self.wait_upload_cleanup()

    def test_large_multipart_cleans_spill_before_forwarding_and_after_cancel(self):
        _, body, content_type = self.large_upload()
        request = (f'POST /v1/audio/transcriptions HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n'
                   f'Content-Type: {content_type}\r\nContent-Length: {len(body)}\r\n'
                   'X-Test-Hold: 1\r\n\r\n').encode()
        connection = socket.create_connection(('127.0.0.1', self.port), timeout=15)
        try:
            connection.sendall(request + body)
            self.wait(lambda: Path(str(self.marker) + '.upload-ready').exists())
            ready = Path(str(self.marker) + '.upload-ready')
            self.wait(lambda: ready.read_text() == hashlib.sha256(body).hexdigest())
            self.assertFalse(list(self.proxy_tmp.glob('multipart-*')),
                             'v280 restores the buffered body and releases the parsed form')
            connection.close()
            self.wait_upload_cleanup()
            self.assertFalse(Path(str(self.marker) + '.upload-release').exists())
        finally:
            connection.close()
            Path(str(self.marker) + '.upload-release').touch()

    def test_unknown_model_does_not_start_any_backend(self):
        with self.assertRaises(HTTPError):
            self.request('unknown')
        self.assertFalse(self.marker.exists())


class EmptyRoster(unittest.TestCase):
    def test_proxy_serves_with_no_models_and_a_disk_store(self):
        # A freshly installed host has no model selected (hosts/*/models.nix).
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            port = free_port()
            (root / 'config.json').write_text(json.dumps(
                {'models': {}, 'store': {'path': str(root / 'activity.sqlite')}, 'captureBuffer': 0}))
            with (root / 'log').open('w+') as log:
                proc = subprocess.Popen([os.environ['LLAMA_SWAP'], '-config', str(root / 'config.json'),
                                         '-listen', f'127.0.0.1:{port}'], stdout=log, stderr=log)
                try:
                    deadline = time.monotonic() + 10
                    while True:
                        try:
                            with urlopen(f'http://127.0.0.1:{port}/health', timeout=2) as response:
                                self.assertEqual(response.read(), b'OK')
                            break
                        except (URLError, ConnectionError):
                            if proc.poll() is not None or time.monotonic() > deadline:
                                log.seek(0)
                                self.fail(log.read())
                            time.sleep(0.1)
                    with urlopen(f'http://127.0.0.1:{port}/v1/models', timeout=2) as response:
                        self.assertEqual(json.load(response)['data'], [])
                    self.assertTrue((root / 'activity.sqlite').exists())
                finally:
                    proc.terminate()
                    proc.wait(timeout=10)


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--backend':
        backend(*sys.argv[2:])
    else:
        unittest.main()
