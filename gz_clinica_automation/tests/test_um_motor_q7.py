# -*- coding: utf-8 -*-
"""Q7 (decisão do dono, 11/11/2026): um motor de mensagens para a clínica — a fila do
`gz_clinica_whatsapp`.

Eram dois: a fila da clínica (D-1, H-2 com botões, aviso de cancelamento, falta, NPS, recall) e as
réguas do `gz_automation` sobre as fontes da clínica (véspera, satisfação, retorno). Cada correção
tinha de ser feita duas vezes (a A1 foi), e a régua não sabia quem tem as mensagens suspensas
(ENG-02). As fontes da clínica deixam de existir para réguas novas; a migração arquiva as réguas
que havia, com a nota no nome. A interpretação das respostas (`gz_registrar_confirmacao`,
`gz_registrar_nps`) continua aqui. Vermelho contra `7bd4b8a`.
"""
import importlib.util
import pathlib

from odoo.tests import TransactionCase, tagged

MIGRACAO = (pathlib.Path(__file__).parents[1] / "migrations" / "19.0.5.0.0"
            / "post-10-um_motor.py")


def _migrar(cr, versao):
    spec = importlib.util.spec_from_file_location("gz_clinica_automation_q7", MIGRACAO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    modulo.migrate(cr, versao)


@tagged("post_install", "-at_install", "gz_clinica_automation", "gz_lote_b")
class TestUmMotorParaAClinica(TransactionCase):

    def test_regua_nova_nao_oferece_evento_da_clinica(self):
        Fonte = self.env["gz.evento.fonte"]
        self.assertFalse([c for c in Fonte._gz_eventos() if c.startswith("clinica.")])
        self.assertFalse([c for c, _r in Fonte._gz_selection_fontes()
                          if (c or "").startswith("clinica.")])

    def _regua_sql(self, nome, fonte):
        self.env.cr.execute("""
            INSERT INTO gz_regua (name, company_id, fonte, canal, active, sequence, offset_horas,
                                  janela_horas, hora_inicio, hora_fim)
            VALUES (%s, %s, %s, 'whatsapp', TRUE, 10, -24, 4, 9, 19) RETURNING id""",
                            (nome, self.env.company.id, fonte))
        return self.env["gz.regua"].browse(self.env.cr.fetchone()[0])

    def test_migracao_arquiva_as_reguas_da_clinica_com_a_nota(self):
        clinica = [self._regua_sql("Véspera", "clinica.consulta_proxima"),
                   self._regua_sql("Satisfação", "clinica.consulta_finalizada"),
                   self._regua_sql("Retorno", "clinica.retorno_previsto")]
        do_rh = self._regua_sql("Cobrança de nota PJ", "rh.repasse_sem_nota")
        _migrar(self.env.cr, "19.0.4.4.0")
        self.env.invalidate_all()
        for regua in clinica:
            self.assertFalse(regua.active)
            self.assertIn("fila do WhatsApp da clínica", regua.name)
        self.assertTrue(do_rh.active, "o gz_automation segue para RH e cobrança")
        self.assertEqual(do_rh.name, "Cobrança de nota PJ")
        _migrar(self.env.cr, "19.0.4.4.0")
        self.env.invalidate_all()
        self.assertEqual(clinica[0].name.count("fila do WhatsApp da clínica"), 1,
                         "rodar de novo não repete a nota")

    def test_a_interpretacao_das_respostas_continua(self):
        Consulta = type(self.env["gz.clinica.consulta"])
        self.assertTrue(hasattr(Consulta, "gz_registrar_confirmacao"))
        self.assertTrue(hasattr(Consulta, "gz_registrar_nps"))
