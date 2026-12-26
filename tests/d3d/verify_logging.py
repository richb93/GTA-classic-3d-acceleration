"""Run INI selection, migration and opt-in logging in each embedded DX backend.

File operations are simulated in memory. No installation, profiles or logs
are modified on the host. Run with Python 3 and Unicorn 2.1.4.
"""
import sys
from verify_dx import Driver, start, shutdown

OLD_LOG=b'Existing log from a previous run\r\n'

def exercise(r, enabled, copies=0, seed=False):
    r.log[:]=OLD_LOG
    prior=r.legacy_settings.copy() if r.legacy_settings is not None else None
    start(r)
    shutdown(r)
    assert r.count['GetFileAttributesA'] and r.count['CopyFileA']==copies
    assert r.legacy_settings==prior
    # The selector reads the flag only once, before selecting the renderer.
    ops=[(op,v) for op,key,v in r.profile_calls if key=='LogFile']
    expect=[('GetPrivateProfileStringA','')]
    if seed:expect.append(('WritePrivateProfileStringA','0'))
    assert ops==expect,ops
    if seed and r.ini_writable:assert r.settings['LogFile']=='0'
    if enabled:
        assert r.log_opens==[(r.log_path,2)],r.log_opens
        if r.log_writable:
            tag=b'DirectDraw' if r.software else b'Direct3D'
            assert r.log.startswith(b'M17') and b'Renderer ready: '+tag in r.log,r.log
            assert OLD_LOG not in r.log and r.count['CloseHandle']
            return
    else:
        assert not r.log_opens
    assert r.log==OLD_LOG and not r.count['WriteFile']

def cases(y,renderer):
    def guest():
        return Driver(y,renderer=renderer)
    n=0
    # These are values *returned* by the profile API. Windows may trim a
    # value before this point. The game treats only a single 1 as enabled.
    for flag in (None,'','0','00','01','10','1x','yes','true','-1','1'*64,'1'):
        r=guest()
        if flag is not None:r.settings['LogFile']=flag
        exercise(r,flag=='1',seed=not flag)
        n+=1
    # Runtime path, including dots and spaces, determines INI and LOG names.
    r=guest()
    r.path=r'D:\Classic Games\GTA.1\Game Test.v2.exe'
    r.settings['LogFile']='1'
    exercise(r,True)
    n+=1
    # The entire legacy file is copied on the first run. A non-renderer
    # setting must survive both migration and introduction of the new key.
    for flag in (None,'1'):
        r=guest()
        r.ini_exists=False
        r.legacy_settings=dict(r.settings,Width=800,FrameRate='30',Other='saved')
        if flag is not None:r.legacy_settings['LogFile']=flag
        r.settings.clear()
        exercise(r,flag=='1',copies=1,seed=flag is None)
        assert r.ini_exists and r.settings==dict(r.legacy_settings,LogFile=flag or '0')
        n+=1
    # Ignore the old file, even when it would switch on logging.
    r=guest()
    r.legacy_settings={'Renderer':'Glide','LogFile':'1'}
    exercise(r,False,seed=True)
    n+=1
    # A failed file open must not keep retrying at every log site.
    r=guest()
    r.settings['LogFile']='1'
    r.log_writable=False
    exercise(r,True)
    n+=1
    if renderer=='DirectDraw':
        # No files to import. With a read-only directory both defaults
        # still apply in memory and no new settings file is expected.
        for writable in (True,False):
            r=guest()
            r.ini_exists=False
            r.hal=False # No hardware accelerator, software RGB device only.
            r.settings.clear()
            r.ini_writable=writable
            exercise(r,False,copies=1,seed=True)
            assert r.ini_exists==writable
            assert r.settings==({'Renderer':'DirectDraw','LogFile':'0'} if writable else {})
            n+=1
    print('PASS',y,renderer,n,'settings and log file cases')
    return n

if __name__=='__main__':
    if not __debug__:sys.exit('Enable Python assertions.')
    print(sum(cases(y,mode) for y in (97,69,61) for mode in ('DirectDraw','Direct3D')),
          'cases passed')
