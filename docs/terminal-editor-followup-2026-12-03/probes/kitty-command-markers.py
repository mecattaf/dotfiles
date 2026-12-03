import json, pathlib
from kitty.fast_data_types import Screen, set_options
from kitty.options.types import defaults
from kitty.window import cmd_output, as_text

base=pathlib.Path('/tmp/dotfiles-followup-20261203/osc133-y9zx4cv2')
class Callbacks:
    def __getattr__(self,name):
        return lambda *args:None

set_options(defaults)
def screen():
    cb=Callbacks()
    return Screen(cb,40,120,100,10,20,0,cb)
def feed(s,b):
    data=memoryview(b)
    while data:
        dest=s.test_create_write_buffer();n=s.test_commit_write_buffer(data,dest);data=data[n:];s.test_parse_written_data(None)
def facts(s):
    last=cmd_output(s)
    full=as_text(s,add_history=True,as_ansi=False)
    return {'last_command_output':last,'full_has_old_output':'HC_LIVE_PROBE_OUTPUT' in full,'last_has_old_output':'HC_LIVE_PROBE_OUTPUT' in last,'last_has_new_output':'HC_AFTER_REATTACH_OUTPUT' in last}
fresh=screen();feed(fresh,(base/'attach-paint.bin').read_bytes());initial=facts(fresh)
feed(fresh,(base/'hc-live.bin').read_bytes());live=facts(fresh)
reattached=screen();feed(reattached,(base/'reattach-paint.bin').read_bytes());repaint=facts(reattached)
feed(reattached,(base/'hc-live-after-reattach.bin').read_bytes());after=facts(reattached)
feed(fresh,(base/'reattach-paint.bin').read_bytes());same=facts(fresh)
result={'kitty':'0.50.0','initial_paint':initial,'fresh_live':live,'new_kitty_reattach_paint':repaint,'new_kitty_after_fresh_command':after,'same_kitty_after_repaint':same}
# Kitty's embedded interpreter is optimized; use explicit errors rather than assert.
if live['last_command_output'].strip()!='HC_LIVE_PROBE_OUTPUT':raise RuntimeError('live output was not correctly delimited')
if not repaint['full_has_old_output']:raise RuntimeError('repaint did not retain visible old text')
if repaint['last_command_output'].strip()=='HC_LIVE_PROBE_OUTPUT':raise RuntimeError('unexpected historical delimiter preservation')
if not repaint['last_has_old_output'] or 'printf ' not in repaint['last_command_output']:raise RuntimeError('repaint expected undelimited prompt+command+output')
if after['last_command_output'].strip()!='HC_AFTER_REATTACH_OUTPUT':raise RuntimeError('new command after reconnect was not correctly delimited')
result['checks_passed']=True
pathlib.Path('/tmp/dotfiles-followup-20261203/kitty-command-marker-results.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2))
