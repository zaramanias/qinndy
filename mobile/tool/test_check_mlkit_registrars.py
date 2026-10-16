"""Inspection regression: class/name presence alone must never pass."""
import unittest
from check_mlkit_registrars import registrar_status, REGISTRARS

NAME = REGISTRARS[0]
PREFIX = """Class #0
  Class descriptor  : 'Lcom/google/mlkit/common/internal/CommonComponentRegistrar;'
  Access flags      : 0x0001 (PUBLIC)
  Direct methods    -
"""
METHOD = """    #0 : (in Lcom/google/mlkit/common/internal/CommonComponentRegistrar;)
      name : '<init>'
      type : '()V'
      access : 0x10001 (PUBLIC CONSTRUCTOR)
      code -
      registers : 1
"""


class RegistrarInspectionTests(unittest.TestCase):
    def test_public_constructor_with_code(self):
        self.assertTrue(registrar_status(PREFIX + METHOD + '  Virtual methods -\n', NAME)['public_no_arg_constructor'])

    def test_original_class_only_release_fails(self):
        self.assertFalse(registrar_status(PREFIX + '  Virtual methods -\n', NAME)['public_no_arg_constructor'])

    def test_invalid_constructors_and_other_public_method_never_pass(self):
        for changed in [METHOD.replace('0x10001','0x10002'),
                        METHOD.replace("'()V'", "'(I)V'"),
                        METHOD.replace("'<init>'", "'getComponents'"),
                        METHOD.replace('code -\n      registers : 1','code : (none)')]:
            with self.subTest(method=changed):
                self.assertFalse(registrar_status(PREFIX + changed + '  Virtual methods -\n', NAME)['public_no_arg_constructor'])

    def test_other_class_cannot_supply_missing_constructor(self):
        other = (PREFIX + METHOD).replace('CommonComponentRegistrar','OtherRegistrar')
        status = registrar_status(PREFIX + '  Virtual methods -\n' + other, NAME)
        self.assertFalse(status['public_no_arg_constructor'])


if __name__ == '__main__': unittest.main()
