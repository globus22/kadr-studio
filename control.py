"""Stop only the matching local Kadr instance. Optional user-managed logon shortcut."""
import http.client,os,time,sys,subprocess,pathlib
import new_channel
new_channel.configure(())
root=pathlib.Path(__file__).resolve().parent
store=pathlib.Path(os.getenv('STUDIO_DATA') or root/'data')
def stop():
    port=int(os.getenv('STUDIO_PORT','17645'))
    try:
        c=http.client.HTTPConnection('127.0.0.1',port,timeout=4)
        c.request('POST','/api/exit',b'{}',{'X-Studio':'1','X-Local-Pid':(store/'service.pid').read_text('ascii').strip()})
        r=c.getresponse()
        if r.status!=200:raise SystemExit('Не удалось остановить студию. Дождитесь завершения сборок и отправок.')
        c.close()
        time.sleep(1.5)
    except (ConnectionRefusedError,FileNotFoundError):pass
if __name__=='__main__':stop()

