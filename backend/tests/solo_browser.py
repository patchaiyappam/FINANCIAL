"""Local-only browser test fixture using the disposable integration test DB."""
from test_api_lifecycle import ApiLifecycleTests, ROOT
from flask import send_from_directory
from werkzeug.serving import make_server
import subprocess,threading

ApiLifecycleTests.setUpClass()
try:
    app=ApiLifecycleTests.app
    @app.get('/js/config.js')
    def config():
        return """const API_BASE_URL='';
        window.supabase={auth:{getSession:async()=>({data:{session:location.pathname.includes('admin')?
        {access_token:'test',user:{email:'local@test'}}:null}}), onAuthStateChange:()=>{} }}""",200,{'Content-Type':'text/javascript'}
    @app.get('/')
    @app.get('/<path:name>')
    def assets(name='index.html'):
        return send_from_directory(ROOT/'frontend',name)
    ApiLifecycleTests().setUp()
    with make_server('127.0.0.1',0,app) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            subprocess.run(['node','backend/tests/solo_ui.cjs',str(server.server_port)],check=True,timeout=150)
        finally: server.shutdown()
finally:
    ApiLifecycleTests.tearDownClass()
