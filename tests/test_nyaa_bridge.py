import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch
from http.server import ThreadingHTTPServer
from nyaa_bridge import bridge as b

# Synthetic, local fixture: enough bytes to satisfy the image signature check.
PNG=b'\x89PNG\r\n\x1a\nfixture'

def ben(x):
    if isinstance(x,int):return b'i'+str(x).encode()+b'e'
    if isinstance(x,bytes):return str(len(x)).encode()+b':'+x
    if isinstance(x,list):return b'l'+b''.join(map(ben,x))+b'e'
    return b'd'+b''.join(ben(k)+ben(x[k]) for k in sorted(x))+b'e'

def archive(names):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        for name,data in names:z.writestr(name,data)
    return buf.getvalue()

class Tests(unittest.TestCase):
    def test_rss(self):
        data=b'<rss xmlns:nyaa="https://nyaa.si/xmlns/nyaa"><channel><item><title>Test Manga</title><guid>https://nyaa.si/view/123</guid><nyaa:categoryId>3_1</nyaa:categoryId><nyaa:seeders>12</nyaa:seeders></item><item><title>Other</title><guid>https://nyaa.si/view/124</guid><nyaa:categoryId>1_2</nyaa:categoryId></item></channel></rss>'
        self.assertEqual([(x['id'],x['seeds']) for x in b.parse_rss(data)],[('123',12)])
    def test_torrent_groups(self):
        files=[{b'path':[b'Volume 10.cbz'],b'length':10},{b'path':[b'Volume 2.cbz'],b'length':2},{b'path':[b'Chapter 3',b'10.png'],b'length':5},{b'path':[b'Chapter 3',b'2.png'],b'length':5}]
        raw=ben({b'announce':b'udp://tracker.example:80',b'info':{b'name':b'Fixture',b'files':files,b'pieces':b'123'}})
        name,digest,decoded,trackers=b.parse_torrent(raw)
        self.assertEqual(name,'Fixture'); self.assertEqual(len(digest),40);self.assertEqual(len(trackers),1)
        groups=list(b.chapter_groups(decoded).values())
        self.assertEqual([g['name'] for g in groups],['Chapter 3','Volume 2','Volume 10'])
        self.assertTrue(groups[0]['files'][0][0].endswith('2.png'))
    def test_metadata_download_url(self):
        raw=ben({b'info':{b'name':b'Fixture.cbz',b'length':5,b'pieces':b'123'}})
        with tempfile.TemporaryDirectory() as tmp:
            app=b.Companion('mock-token',tmp)
            try:
                with patch.object(b,'request',return_value=raw) as fetch:
                    self.assertEqual(len(app.metadata_for('123')['groups']),1)
                fetch.assert_called_once_with('https://nyaa.si/download/123.torrent',{'nyaa.si'},max_bytes=b.MAX_TORRENT)
            finally:
                app.pool.shutdown()
    def test_individual_chapter_entries(self):
        groups=b.chapter_groups([('Book/Book ch01-10.cbz',25),('Book/Book ch11-20.cbz',25),('Book/Chapter 20.5.cbz',25)])
        entries=b.reading_entries(groups)
        self.assertEqual(len(entries),21)
        self.assertEqual([e['name'] for e in entries.values()],[f'Chapter {n}' for n in range(1,21)]+['Chapter 20.5'])
        self.assertIsNone(b.named_chapter('Book ch1-300'))
        self.assertIsNone(b.named_chapter('Book ch1-2.5'))
    def test_chapter_index_paths_and_no_guess(self):
        names=['pack.cbz/Chapter 1/1.png','pack.cbz/Chapter 1/2.png','pack.cbz/Chapter 2.cbz/1.png','pack.cbz/Chapter 2.cbz/2.png']
        result=b.chapter_index(names,'Book ch01-02')
        self.assertEqual(result,{'chapters':{'1':[0,1],'2':[2,3]},'complete':True})
        numeric=['pack.cbz/001/1.png','pack.cbz/001/2.png','pack.cbz/002/1.png','pack.cbz/002/2.png']
        self.assertEqual(b.chapter_index(numeric,'Book ch01-02'),result)
        flat=['pack.cbz/001.png','pack.cbz/002.png','pack.cbz/003.png','pack.cbz/004.png']
        self.assertEqual(b.chapter_index(flat,'Book ch01-02'),{'chapters':{},'complete':False})
        conflict=['pack.cbz/ch01/ch02-p1.png']
        self.assertEqual(b.chapter_index(conflict,'Book ch01-02')['chapters'],{})
        groups={'a'*16:{'name':'Book ch01-02'}}
        self.assertEqual([e['name'] for e in b.reading_entries(groups,{'a'*16:{'chapters':{},'complete':False}}).values()],['Full archive: Book ch01-02'])
    def test_chapter_selection_shares_prepared_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=b.Companion('mock-token',tmp)
            rid='123'; group='c'*16; label='Book ch1-2.cbz'; path='Book/'+label
            zipped=archive([('Chapter 2/2.png',PNG+b'22'),('Chapter 1/2.png',PNG+b'12'),('Chapter 1/1.png',PNG+b'11'),('Chapter 2/1.png',PNG+b'21')])
            app.metadata[rid]={'name':'Book','hash':'b'*40,'trackers':[],'release':{},'groups':{group:{'name':'Book ch1-2','files':[(path,len(zipped))],'size':len(zipped)}}}
            file={'id':7,'path':'/'+path,'bytes':len(zipped),'selected':1}
            def rd(endpoint,fields=None):
                if endpoint=='/torrents/addMagnet':return {'id':'ABC'}
                if endpoint=='/torrents/info/ABC':return {'status':'downloaded','files':[file],'links':['https://real-debrid.com/link']}
                if endpoint=='/unrestrict/link':return {'download':'https://download.real-debrid.com/file','filename':label}
                raise AssertionError(endpoint)
            app.rd=Mock(side_effect=rd)
            def fetch(url,hosts,**kwargs):
                Path(kwargs['output']).write_bytes(zipped);return len(zipped)
            try:
                details=app.details(rid); self.assertEqual([x['name'] for x in details['chapters']],['Chapter 2','Chapter 1'])
                with patch.object(b,'request',side_effect=fetch) as download:
                    first=app.start(rid,b.virtual_key(group,'1'))
                    second=app.start(rid,b.virtual_key(group,'2'))
                self.assertEqual(download.call_count,1)
                rec=next(iter(app.sessions.values()))
                self.assertEqual([rec['pages'][int(url.rsplit('/',1)[-1])].read_bytes()[-2:] for url in first['pages']],[b'11',b'12'])
                self.assertEqual([rec['pages'][int(url.rsplit('/',1)[-1])].read_bytes()[-2:] for url in second['pages']],[b'21',b'22'])
                self.assertEqual(sum(x.args[0]=='/torrents/addMagnet' for x in app.rd.call_args_list),1)
            finally:app.pool.shutdown()
    def test_private_listen_addresses(self):
        for ip in ('127.0.0.1','192.168.1.5','10.2.3.4','172.31.4.5','100.64.1.2'):
            self.assertTrue(b.allowed_listen_ip(ip),ip)
        for ip in ('0.0.0.0','8.8.8.8','172.32.1.1','100.128.1.1','192.168.0.999','127.0.0.2','example.org'):
            self.assertFalse(b.allowed_listen_ip(ip),ip)
    def test_title_matching_and_merge(self):
        self.assertTrue(b.same_series('[Group] Test Book (ch01-62)', ['Test Book']))
        self.assertTrue(b.same_series('Test.Book.Vol.2', ['Test Book']))
        self.assertFalse(b.same_series('Test Book Sequel ch01-62', ['Test Book']))
        self.assertFalse(b.same_series('Another Test Book ch01-62', ['Test Book']))
        def record(rid,labels):
            return rid,{'groups':b.chapter_groups([(f'Fixture/{name}.cbz',100) for name in labels]),'release':{'date':0,'seeds':10}}
        a=record('123',['Test Book ch01-62'])
        c=record('124',['Test Book ch63-250'])
        separate=record('125',['Test Book Chapter 20'])
        merged=b.merge_series([a,c,separate],{})
        self.assertEqual(len(merged),250)
        self.assertEqual(merged[0]['name'],'Chapter 250')
        self.assertTrue(next(e for e in merged if e['name']=='Chapter 20')['url'].startswith('nyaa:125:'))
        self.assertEqual(merged[-1]['name'],'Chapter 1')
    def test_series_index_avoids_rd_and_unrelated_releases(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=b.Companion('mock-token',tmp)
            def release(rid,title,seeds):return {'id':rid,'title':title,'date':0,'seeds':seeds,'cover':'','size':'10 MiB'}
            a=release('123','Test Book ch01-62',20); c=release('124','Test Book ch63-250',5); bad=release('125','Test Book Sequel ch01-62',99)
            app.nyaa_search=Mock(side_effect=lambda q,sort:[a,bad] if sort=='seeds' else [c,bad])
            app.kitsu_aliases=Mock(return_value=([],''));app.rd=Mock(side_effect=AssertionError('unexpected RD request'))
            def metadata(rid):
                self.assertIn(rid,('123','124'));r=a if rid=='123' else c
                return {'groups':b.chapter_groups([(r['title']+'.cbz',100)]),'release':r}
            app.metadata_for=Mock(side_effect=metadata)
            try:
                results=app.search('Test Book','seeds',False)
                self.assertEqual(results['list'][0]['link'],'series:Test%20Book')
                merged=app.series('Test Book',False)
                self.assertEqual(merged['status'],'ready');self.assertEqual(len(merged['chapters']),250)
                app.rd.assert_not_called()
            finally:app.pool.shutdown();app.series_pool.shutdown()
    def test_match_must_be_unique(self):
        self.assertEqual(b.rd_files({'files':[{'id':5,'path':'/Volume.cbz','bytes':20}]},[('Book/Volume.cbz',20)]),[5])
        with self.assertRaises(b.BridgeError):b.rd_files({'files':[{'id':5,'path':'/Volume.cbz','bytes':21}]},[('Book/Volume.cbz',20)])
    def test_nested_cbz_and_sorting(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.zip'; path.write_bytes(archive([('volume.cbz',archive([('10.png',PNG+b'10'),('2.png',PNG+b'2')]))]))
            extractor=b.Extractor(tmp);extractor.extract(path,'wrapped.zip')
            self.assertEqual([p.read_bytes()[-2:] for p in extractor.result()],[b'e2',b'10'])
    def test_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test.zip';path.write_bytes(archive([('../escape.png',PNG)]))
            with self.assertRaises(b.BridgeError):b.Extractor(tmp).extract(path,'test.zip')
    def test_https_hosts(self):
        self.assertTrue(b.allowed_host('https://7.download.real-debrid.com/d/abcd',{'real-debrid.com','.real-debrid.com'}))
        self.assertFalse(b.allowed_host('https://real-debrid.com.evil.example/d/abcd',{'real-debrid.com','.real-debrid.com'}))
        self.assertFalse(b.allowed_host('https://api.real-debrid.com@evil.example/',{'api.real-debrid.com'}))
    def test_mock_rd_workflow_and_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=b.Companion('mock-token',tmp)
            key='a'*16; rid='123'; path='Book/Volume 1.cbz'; zipped=archive([('2.png',PNG+b'2'),('1.png',PNG+b'1')])
            app.metadata[rid]={'name':'Book','hash':'a'*40,'trackers':[],'release':{},'groups':{key:{'name':'Volume 1','files':[(path,len(zipped))],'size':len(zipped)}}}
            file={'id':7,'path':'/'+path,'bytes':len(zipped),'selected':1}
            calls=[]
            state={'selected':False}
            def rd(endpoint,fields=None):
                calls.append((endpoint,fields))
                if endpoint=='/torrents/addMagnet':return {'id':'ABC'}
                if endpoint=='/torrents/info/ABC':return {'status':'downloaded' if state['selected'] else 'waiting_files_selection','files':[file],'links':['https://real-debrid.com/link']}
                if endpoint=='/torrents/selectFiles/ABC':state['selected']=True;return {}
                if endpoint=='/unrestrict/link':return {'download':'https://download.real-debrid.com/file','filename':'Volume 1.cbz'}
                raise AssertionError(endpoint)
            app.rd=Mock(side_effect=rd)
            app.stop.wait=Mock(return_value=False)
            def fetch(url,hosts,**kwargs):
                Path(kwargs['output']).write_bytes(zipped);return len(zipped)
            with patch.object(b,'request',side_effect=fetch):
                result=app.start(rid,key)
                second=app.start(rid,key)
            self.assertEqual(result,second);self.assertEqual(result['status'],'ready');self.assertEqual(len(result['pages']),2)
            self.assertEqual([p for p in calls if p[0]=='/torrents/selectFiles/ABC'],[('/torrents/selectFiles/ABC',{'files':'7'})])
            self.assertEqual(sum(x[0]=='/torrents/addMagnet' for x in calls),1)
            server=ThreadingHTTPServer(('127.0.0.1',0),b.Handler);server.app=app;server.key='mock-key';port=server.server_port;server.allowed_hosts={f'127.0.0.1:{port}'}
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            url=f'http://127.0.0.1:{port}'+result['pages'][0]
            try:
                with self.assertRaises(urllib.error.HTTPError) as e:urllib.request.urlopen(url)
                self.assertEqual(e.exception.code,401)
                req=urllib.request.Request(url,headers={'X-Companion-Key':'mock-key'})
                with urllib.request.urlopen(req) as response:self.assertEqual(response.read(),PNG+b'1')
            finally:server.shutdown();server.server_close();app.pool.shutdown()

if __name__=='__main__':unittest.main()
