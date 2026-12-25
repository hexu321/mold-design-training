"""Minimal evidence-structure regression. Artificial fixtures, no design decisions."""
import json, tempfile, unittest
from copy import deepcopy
from pathlib import Path
import review_training as r

class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.a=self.write('a','input')
        self.b=self.write('b','evidence')
        self.c=self.write('c','changes')
        self.policy=dict(mode='辅导',steps=[dict(name=x,checks={x:dict(depends=['x'])}) for x in ('选型','局部','整模')])
        self.plan=self.root/'p.json'
        self.row=dict(status='主审已核',versions={'x':self.a['sha256']},finding='local',evidence=[self.b])
        self.rep=dict(hint=False,inputs={'x':self.a},checks={s['name']:deepcopy(self.row) for s in self.policy['steps']})
    def write(self,n,text):
        p=self.root/n
        p.write_text(text,encoding='utf8')
        return dict(path=n,sha256=r.digest(p),where='L1')
    def call(self):
        self.rep['plan_sha256']=self.write('p.json',json.dumps(self.policy))['sha256']
        return r.review(self.root,self.plan,self.rep)
    def test_template(self):
        s=r.prepare('盲测')
        self.write('p.json',json.dumps(s))
        report=r.form(self.plan)
        self.assertIsNone(report['hint'])
        report['hint']=False
        self.assertEqual(r.review(self.root,self.plan,report)['stage'],'选型')
    def test_review(self):
        self.assertEqual(len(self.call()['completed']),3)
        for key in list(self.rep['checks']):
            saved=self.rep['checks'].pop(key)
            self.assertEqual(self.call()['stage'],key)
            self.rep['checks'][key]=saved
        self.rep['inputs']['x']=self.c
        self.assertEqual(self.call()['stage'],'选型')
        self.rep['inputs']['x']=self.a
        self.rep['checks']['局部']['status']='未验证'
        self.assertEqual(self.call()['stage'],'局部')
        self.policy['mode']='盲测'
        self.assertIn('禁止提示',self.call()['action'])
        self.rep['hint']=True
        self.assertFalse(self.call()['independent'])
    def test_approval(self):
        item=self.policy['steps'][0]['checks']['选型']
        item.update(baseline='A',approved=[self.c['sha256']])
        record=self.rep['checks']['选型']
        record.update(choice='B',comparison=self.b)
        self.assertEqual(self.call()['stage'],'选型')
        record.update(approval=self.c)
        self.assertEqual(len(self.call()['completed']),3)
        self.write('c','different')
        self.assertEqual(self.call()['stage'],'选型')
    def test_case(self):
        q=dict(cases=[dict(id='1',x='A',y=1),dict(id='2',x='A',y=2)],fields=['x'],query={'x':'A'},target='y')
        self.assertTrue(r.analogues(**q)['conflict'])
        q['cases'].append(q['cases'][0])
        self.assertEqual(len(r.analogues(**q)['matches']),2)
        q['query']={'x':'B'}
        self.assertFalse(r.analogues(**q)['matches'])
        with self.assertRaises(ValueError):r.analogues(**dict(q,fields=['x','y']))
    def fixture(self, i, variant='normal', hint=False):
        # Synthetic header fragments exercise bookkeeping only. No CAD geometry is generated.
        d=self.root/'X'/'子代理答卷'/'batch'/str(i)
        def artifact(rel,text):
            f=d/rel
            f.parent.mkdir(parents=True,exist_ok=True)
            if not isinstance(text,str):text=json.dumps(text)
            f.write_text(text,encoding='utf8')
            return dict(path=rel,sha256=r.digest(f),where='L1')
        def at_root(ref):return dict(ref,path=(d/ref['path']).relative_to(self.root).as_posix())
        docs={}
        files=[]
        for name,txt in [('sample.stp','ISO-10303-21;\nTEST ONLY '+str(i)),('test.dxf','fixture '+str(i)),('initial','first choice '+str(i))]:
            item=artifact('锁定答卷/'+name,txt)
            docs[name]=item['sha256']
            files.append(dict(path=name,bytes=(d/item['path']).stat().st_size,sha256=item['sha256']))
        docs['锁稿.json']=artifact('锁定答卷/锁稿.json',dict(files=files,count=len(files)))['sha256']
        lock=artifact('封存清单.json',docs)
        review=artifact('教师评审.md','60/100\n'+'\n'.join('|%d v|3|test|' % j for j in range(1,21)))
        key='skills/mold-design-training/references/assignment.md'
        inputs={key:artifact('input/'+key,'task')['sha256']}
        ih=artifact('输入清单.json',inputs)['sha256']
        artifact('提示词.txt',d.as_posix()+' '+variant)
        dispatch=dict(agent=str(i),model='test',reasoning_effort='high',fork_context=False,隔离='VERIFIED',提示模板=inputs[key],输入=ih)
        dh=artifact('调度核验.json',dispatch)['sha256']
        session=artifact('session','demo recording')
        evidence=artifact('probe','synthetic boundary fixture '+str(i))
        checks=dict(input_read='allowed',input_write='denied',output_write='allowed',answer='denied',
                    prior='denied',teacher='denied',unlisted='denied',memory='denied',other_tools='denied')
        access=artifact('access',dict(agent=str(i),scope='agent',checks=checks,evidence=evidence,
                                     dispatch=dh,session=session['sha256']))
        a=dict(agent=str(i),first=True,hint=hint,version=r.version_id(d,dispatch,inputs),
               access=access,session=session,
               dispatch=dh,lock=lock['sha256'],review=review['sha256'])
        audit=artifact('独立核验.json',a)
        obs={'u':dict(first='首选正确' if not i else '首选错',final='关键失效' if i else '已复核',proof=review,initial=item)}
        return dict(project='X',rubric='V2',id=str(i),state='已评锁稿',lock=at_root(lock),agent=str(i),first=True,
                    hint=hint,isolation='VERIFIED',version=ih,review=at_root(review),observations=obs,audit=audit)
    def test_versions(self):
        trials=[self.fixture(0),self.fixture(1),self.fixture(2,'changed'),self.fixture(3,hint=True)]
        cfg=dict(project='X',rubric='V2',mechanisms=['u'],trials=trials)
        a,b=r.outcomes(self.root,cfg)['分组'].values()
        self.assertEqual(a['metrics']['u']['首选正确率'],.5)
        self.assertEqual(a['metrics']['u']['关键失效卷'],['1'])
        self.assertTrue(a['同版可重复比较'])
        self.assertFalse(b['同版可重复比较'])
        self.assertEqual(b['ids'],['2'])
        self.assertTrue(r.outcomes(self.root,dict(cfg,trials=trials[:1]))['未取得可比独立样本'])
        trials[2]['agent']='0'
        with self.assertRaises(ValueError):r.trend(self.root,cfg)
    def test_bad_evidence(self):
        a,b=self.fixture(0),self.fixture(1)
        def evaluate(*items):
            return r.outcomes(self.root,dict(project='X',rubric='V2',mechanisms=['u'],trials=items))
        for key,value in [('review',a['review']),('audit',None),('version','made up'),('first',False)]:
            if key=='first':
                self.assertFalse(evaluate(dict(b,first=value))['分组'])
                continue
            with self.assertRaises(ValueError):evaluate(dict(b,**{key:value}))
        with self.assertRaises(ValueError):evaluate(b,dict(id='1',state='未锁'))
        c=deepcopy(b)
        c['observations']['u']['initial']=c['observations']['u']['proof']
        with self.assertRaises(ValueError):evaluate(c)
        d=(self.root/b['lock']['path']).parent
        for f in ['session','access','提示词.txt','input/skills/mold-design-training/references/assignment.md','锁定答卷/sample.stp']:
            before=(d/f).read_bytes()
            (d/f).write_text('changed')
            with self.assertRaises(ValueError):evaluate(b)
            (d/f).write_bytes(before)
        self.assertEqual(len(evaluate(a,b)['分组']),1)
    def test_worker_is_not_agent(self):
        t=self.fixture(0)
        d=(self.root/t['lock']['path']).parent
        audit=r.read(d/'独立核验.json')
        original=r.read(d/'access')
        for field,val in [('scope','process'),('agent','other'),('session','missing'),
                          ('checks',dict(original['checks'],unlisted='allowed')),('checks',{})]:
            (d/'access').write_text(json.dumps(dict(original,**{field:val})),encoding='utf8')
            audit['access']['sha256']=r.digest(d/'access')
            (d/'独立核验.json').write_text(json.dumps(audit),encoding='utf8')
            t['audit']['sha256']=r.digest(d/'独立核验.json')
            with self.assertRaisesRegex(ValueError,'入口'):
                r.trend(self.root,dict(project='X',rubric='V2',trials=[t]))
    def test_reused_part(self):
        a,b=self.fixture(0),self.fixture(1)
        d=(self.root/b['lock']['path']).parent
        m=r.read(d/'封存清单.json')
        p=d/'锁定答卷/sample.stp'
        p.write_bytes((d.parent/'0/锁定答卷/sample.stp').read_bytes())
        m[p.name]=r.digest(p)
        (d/'封存清单.json').write_text(json.dumps(m))
        b['lock']['sha256']=r.digest(d/'封存清单.json')
        with self.assertRaisesRegex(ValueError,'重复使用'):
            r.trend(self.root,dict(project='X',rubric='V2',trials=[a,b]))
    def test_no_prescribed_choice(self):
        item=self.policy['steps'][0]['checks']['选型']
        item['options']=['A','B']
        entry=self.rep['checks']['选型']
        self.assertEqual(self.call()['stage'],'选型')
        entry.update(choice='B',basis='same boundary',reasons=dict(A='blocked',B='separated'))
        self.assertEqual(len(self.call()['completed']),3)
        entry.update(choice='A',reasons=dict(A='clear after motion change',B='overlap'))
        self.assertEqual(len(self.call()['completed']),3)
        entry['reasons'].pop('B')
        self.assertEqual(self.call()['stage'],'选型')
    def test_paths(self):
        with self.assertRaises(ValueError):r.reference(self.root,dict(self.b,path=__file__))
        with self.assertRaises(ValueError):r.scores(self.root/'a')
        with self.assertRaises(ValueError):r.slides([])

if __name__=='__main__':unittest.main()
