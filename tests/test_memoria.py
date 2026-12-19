import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import memoria
from src.web_server import RadarAPIHandler


class TestMemoria(unittest.TestCase):
    def setUp(self) -> None:
        self.libc = mock.Mock()
        self.libc.mallopt.return_value = 1
        for alvo, valor in (("_LIBC", self.libc), ("_ultima", None)):
            p = mock.patch.object(memoria, alvo, valor)
            p.start()
            self.addCleanup(p.stop)

    def test_limita_arenas(self) -> None:
        self.assertTrue(memoria.limitar_arenas())
        self.libc.mallopt.assert_called_once_with(-8, 2)

    def test_devolve_no_maximo_uma_vez_por_intervalo(self) -> None:
        with mock.patch.object(memoria.time, "monotonic", side_effect=[5.0, 64.0, 65.0]):
            self.assertEqual([memoria.devolver_memoria() for _ in range(3)], [True, False, True])
        self.assertEqual(self.libc.malloc_trim.call_count, 2)

    def test_sem_glibc_nao_faz_nada(self) -> None:
        with mock.patch.object(memoria, "_LIBC", None):
            self.assertFalse(memoria.limitar_arenas())
            self.assertFalse(memoria.devolver_memoria())

    def test_servidor_devolve_ao_fim_do_pedido_mesmo_com_conexao_caida(self) -> None:
        handler = RadarAPIHandler.__new__(RadarAPIHandler)
        with mock.patch("http.server.BaseHTTPRequestHandler.handle", side_effect=BrokenPipeError):
            handler.handle()
        self.libc.malloc_trim.assert_called_once_with(0)

    @unittest.skipUnless(sys.platform.startswith("linux"), "só no Linux")
    def test_chamadas_reais_no_linux(self) -> None:
        with mock.patch.object(memoria, "_LIBC", memoria._carregar_glibc()):
            if memoria._LIBC is None:
                self.skipTest("sem glibc")
            self.assertTrue(memoria.limitar_arenas())
            self.assertTrue(memoria.devolver_memoria())


if __name__ == "__main__":
    unittest.main()
