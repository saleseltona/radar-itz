import os
import unittest
from unittest import mock

import main


class ExportarTabelasCsvTest(unittest.TestCase):
    def test_supabase_nao_exporta_por_padrao(self):
        with mock.patch.dict(os.environ, {"RADAR_EXPORTAR_TABELAS_CSV": ""}), \
             mock.patch.object(main, "is_supabase_configured", return_value=True):
            self.assertFalse(main.exportar_tabelas_csv())

    def test_sqlite_local_exporta(self):
        with mock.patch.dict(os.environ, {"RADAR_EXPORTAR_TABELAS_CSV": ""}), \
             mock.patch.object(main, "is_supabase_configured", return_value=False):
            self.assertTrue(main.exportar_tabelas_csv())

    def test_variavel_forca(self):
        with mock.patch.object(main, "is_supabase_configured", return_value=True):
            with mock.patch.dict(os.environ, {"RADAR_EXPORTAR_TABELAS_CSV": "1"}):
                self.assertTrue(main.exportar_tabelas_csv())
        with mock.patch.object(main, "is_supabase_configured", return_value=False):
            with mock.patch.dict(os.environ, {"RADAR_EXPORTAR_TABELAS_CSV": "0"}):
                self.assertFalse(main.exportar_tabelas_csv())


if __name__ == "__main__":
    unittest.main()
