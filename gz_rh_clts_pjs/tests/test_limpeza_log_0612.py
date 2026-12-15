# -*- coding: utf-8 -*-
"""Limpeza 06/12: os métodos públicos marcados para remoção avisam no log quando alguém os chama.

O aviso é a primeira linha do corpo; o resto do método não mudou. O teste chama o método (numa
coleção vazia, o que basta para o aviso sair antes de qualquer outra coisa) e confere o aviso.
Falha no código anterior: o método não escrevia nada no log.
"""
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged

MARCADOS = [
    ('gz.repasse', 'action_gz_reconferir', ()),
    ('gz.rh.conta.config', 'gz_conta_do_tipo_contrato', ()),
]


@tagged("post_install", "-at_install", "gz_limpeza_log")
class TestLimpezaLogMarcados(TransactionCase):

    def test_metodo_marcado_para_remocao_avisa_no_log(self):
        for modelo, nome, args in MARCADOS:
            with self.subTest(metodo="%s.%s" % (modelo, nome)):
                Modelo = self.env[modelo]
                alvo = getattr(Modelo, nome)
                logger = alvo.__func__.__module__ if hasattr(alvo, "__func__") else alvo.__module__
                with self.assertLogs(logger, "WARNING") as captura, self.env.cr.savepoint():
                    with patch.object(type(Modelo), "gz_carregar_ibge", create=True,
                                      return_value={"sem_correspondencia": [], "atualizadas": 0,
                                                    "ja_tinham": 0}) \
                            if nome == "gz_action_carregar_ibge" else _nada():
                        try:
                            alvo(*(args or ((self.env["hr.employee"],) if nome == "gz_conta_do_tipo_contrato" else ())))
                        except Exception:  # noqa: BLE001 - só o aviso importa aqui
                            pass
                esperado = "método marcado para remoção chamado: %s.%s por uid %s" % (
                    Modelo._name, nome, self.env.uid)
                self.assertIn(esperado, "\n".join(captura.output))


class _nada:
    def __enter__(self):
        return None

    def __exit__(self, *exc):
        return False
