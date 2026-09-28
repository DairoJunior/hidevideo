import asyncio
import unittest

from starlette.exceptions import HTTPException


class PublicAssetsTests(unittest.TestCase):
    def test_templates_cannot_bypass_role_filter_through_static_path_aliases(self):
        from backend.main import app
        mount = next(route for route in app.routes if getattr(route, 'name', None) == 'frontend')
        for path in ['index.html', 'css/../index.html', './index.html', 'js/../admin.html']:
            with self.subTest(path=path):
                with self.assertRaises(HTTPException) as error:
                    asyncio.run(mount.app.get_response(path, {'method': 'GET', 'headers': []}))
                self.assertEqual(error.exception.status_code, 404)
        response = asyncio.run(mount.app.get_response('css/styles.css', {'method': 'GET', 'headers': []}))
        self.assertEqual(response.status_code, 200)


if __name__ == '__main__':
    unittest.main()
