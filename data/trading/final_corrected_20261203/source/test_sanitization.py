"""Only the new share-copy sanitizer; no inference or experiment changes."""
import json,unittest
from package_delivery import clean

class Tests(unittest.TestCase):
    def test_credential_name_and_public_schema_collision(self):
        q={'tools':[{'function':{'name':'reset_password','parameters':{'password':{'type':'string'}}}}],
           'password':'password','arguments':'{"password":"password"}'}
        p=clean(q,{'password':'BFCL_SHARED_CREDENTIAL_001'})
        self.assertEqual(q['tools'],p['tools'])
        self.assertEqual(p['password'],'BFCL_SHARED_CREDENTIAL_001')
        self.assertEqual(json.loads(p['arguments']),{'password':'BFCL_SHARED_CREDENTIAL_001'})

    def test_numeric_id_is_not_a_password(self):
        q={'password':'123456','order_id':123456,'arguments':'{"order_id":123456}'}
        p=clean(q,{'123456':'BFCL_SHARED_CREDENTIAL_001'})
        self.assertEqual(p['password'],'BFCL_SHARED_CREDENTIAL_001')
        self.assertEqual(p['order_id'],123456)
        self.assertEqual(p['arguments'],q['arguments'])

    def test_type_preserving_state_and_labelled_expression(self):
        q={'@dict':[['password','example_secret'],['username','public_user']]}
        p=clean(q,{'example_secret':'BFCL_SHARED_CREDENTIAL_001'})
        self.assertEqual(p['@dict'][0],['password','BFCL_SHARED_CREDENTIAL_001'])
        self.assertEqual(p['@dict'][1],q['@dict'][1])
        code="login(password='example_secret')"
        self.assertEqual(clean(code,{'example_secret':'BFCL_SHARED_CREDENTIAL_001'}),"login(password='BFCL_SHARED_CREDENTIAL_001')")

if __name__=='__main__':unittest.main(verbosity=2)
