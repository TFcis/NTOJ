import io
import os
import re
from pathlib import Path

from .util import AsyncTest, AccountContext
from services.pro import ProService, ProConst


class ProTest(AsyncTest):
    async def main(self):
        with AccountContext('admin@test', 'testtest') as admin_session:
            await self._test_pdf_update(admin_session)

            # update tags
            res = admin_session.post('set-tags', data={
                'pro_id': 1,
                'tags': 'GCD',
            })
            self.assertAPIReturnSuccess(res.text)
            err, pro = await ProService.inst.get_pro(1, allow_statuses=ProConst.PRO_STATUS_NORMAL_USER)
            self.assertIsNone(err)
            self.assertEqual(pro.tags, 'GCD')

            res = admin_session.post('set-tags', data={
                'pro_id': 1,
                'tags': '',
            })
            self.assertAPIReturnSuccess(res.text)
            err, pro = await ProService.inst.get_pro(1, allow_statuses=ProConst.PRO_STATUS_NORMAL_USER)
            self.assertIsNone(err)
            self.assertEqual(pro.tags, '')

            # NOTE: test set-tags permission
            with AccountContext('test1@test', 'test') as user_session:
                res = user_session.post('set-tags', data={
                    'pro_id': 1,
                    'tags': 'eazy',
                })
                self.assertAPIReturnValue(res.text, ('Eacces', 'Permission denied'))
                err, pro = await ProService.inst.get_pro(1, allow_statuses=ProConst.PRO_STATUS_NORMAL_USER)
                self.assertIsNone(err)
                self.assertNotEqual(pro.tags, 'eazy')

    async def _test_pdf_update(self, session):
        pdf_url = 'http://localhost:5501/pro/2/cont.pdf'
        pdf_path = Path('problem/2/http/cont.pdf')
        before = session.get('', full_url=pdf_url)
        self.assertEqual(before.status_code, 200)
        before_version = self._pdf_url_version(session)
        old_stat = pdf_path.stat()
        updated = before.content + b'\n% Updated statement\n'
        pack_token = self.get_upload_token(session)
        await self.upload_file(io.BytesIO(updated), len(updated), pack_token, session)
        res = session.post('manage/pro/filemanager', data={
            'reqtype': 'updatesinglefile',
            'pro_id': 2,
            'filename': 'cont.pdf',
            'path': 'http',
            'pack_token': pack_token,
        })
        self.assertAPIReturnSuccess(res.text)
        # Reproduce an update within the same HTTP Last-Modified timestamp.
        os.utime(pdf_path, ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns))
        version = self._pdf_url_version(session)
        self.assertNotEqual(before_version, version)

        stale = session.get('', full_url=pdf_url, headers={'If-None-Match': before.headers['ETag']})
        self.assertEqual(stale.status_code, 200)
        self.assertEqual(stale.content, updated)
        self.assertEqual(stale.headers['Last-Modified'], before.headers['Last-Modified'])
        self.assertNotEqual(stale.headers['ETag'], before.headers['ETag'])
        stale_date = session.get('', full_url=pdf_url, headers={
            'If-Modified-Since': before.headers['Last-Modified'],
        })
        self.assertEqual(stale_date.status_code, 200)

        res = session.get('', full_url=f'{pdf_url}?rev={version}&download=1', headers={
            'Range': 'bytes=0-4',
        })
        self.assertEqual(res.status_code, 206)
        self.assertEqual(res.content, b'%PDF-')
        self.assertEqual(res.headers['ETag'], stale.headers['ETag'])
        self.assertEqual(res.headers['Cache-Control'], 'private, no-cache')
        self.assertEqual(res.headers['Content-Disposition'], 'attachment; filename="pro2.pdf"')
        res = session.get('', full_url=pdf_url, headers={'If-None-Match': stale.headers['ETag']})
        self.assertEqual(res.status_code, 304)

    def _pdf_url_version(self, session):
        res = session.get('pro/2')
        self.assertEqual(res.status_code, 200)
        match = re.search(r'/pro/2/cont\.pdf\?rev=([0-9a-f-]+)', res.text)
        self.assertIsNotNone(match)
        return match.group(1)
