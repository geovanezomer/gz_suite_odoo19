# -*- coding: utf-8 -*-
"""Integração da onda 2 — regras que o coordenador fechou ao juntar as frentes."""
from datetime import timedelta

from odoo.tests import tagged

from .test_ff3_marcas_filiacao import _Familia
from .test_o2a_cancelar_familia import _FamiliaO2a


@tagged("post_install", "-at_install", "gz_o2_integra")
class TestDependenteFalecidoNaoGastaTroca(_Familia):
    """Achado da O2F: o dependente que faleceu saía como saída comum e gastava a troca da família.
    Falhava antes (main 64d70ca): o evento de exclusão vinha com `gz_sem_troca` falso."""

    def _sair(self, dep):
        dep.with_context(gz_motivo="teste").write({"ativo": False})
        evento = self.Evento.search([("vinculo_id", "=", dep.id), ("tipo", "=", "exclusao")],
                                    order="id desc", limit=1)
        self.assertTrue(evento, "a saída registra o evento de exclusão")
        return evento

    def test_falecido_sai_sem_gastar_troca(self):
        dep = self._dep("Dependente Falecido O2")
        # o caminho oficial (o balcão registra o falecimento informado), como nos testes da onda 1/E
        dep.paciente_id._gz_registrar_falecimento(
            self.env.company._gz_hoje() - timedelta(days=1), self.env.user, self.env.company)
        self.assertTrue(self._sair(dep).gz_sem_troca)

    def test_controle_saida_comum_gasta_troca(self):
        self.assertFalse(self._sair(self._dep("Dependente Vivo O2")).gz_sem_troca)


@tagged("post_install", "-at_install", "gz_o2_integra")
class TestConsultaVoltaAoConvenio(_FamiliaO2a):
    """D3 + máxima do dono: o dependente solto pelo cancelamento entra noutra família e a consulta que
    ficou particular volta ao convênio sozinha. Falhava antes: ficava particular até a recepção religar."""

    def test_dependente_solto_entra_noutra_familia_e_a_consulta_volta(self):
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        consulta = self._consulta(dep.paciente_id, dias=10)
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        self.assertFalse(consulta.convenio_id, "o cenário: passou a particular")
        novo_tit = self._titular()
        self._dependente(novo_tit, pessoa=dep.paciente_id)
        self.assertEqual(consulta.convenio_id, self.convenio, "volta ao convênio, sem a recepção")
        self.assertTrue(consulta.gz_carteirinha_id)

    def test_consulta_desmarcada_ou_particular_de_origem_nao_muda(self):
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        particular = self._consulta(dep.paciente_id, convenio_id=False)
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        self._dependente(self._titular(), pessoa=dep.paciente_id)
        self.assertFalse(particular.convenio_id, "a que já era particular continua particular")


from .test_o5b_troca_convenio import _Troca  # noqa: E402 — a família de teste da troca (O5B)


@tagged("post_install", "-at_install", "gz_o2_integra")
class TestDesfazerNaoReligaQuemTrocou(_Troca):
    """O5A × O5B: o vínculo antigo de quem mudou de cooperativa fica "cancelado" (a troca), mas não é
    engano — o "Desfazer cancelamento" religaria a família na cooperativa antiga com o contrato novo
    ativo. Falhava antes da integração: o desfazer não olhava a troca."""

    def test_desfazer_recusa_o_vinculo_antigo_da_troca(self):
        titular, _deps = self._familia(dependentes=1)
        self._trocar(titular)
        self.assertFalse(titular.ativo, "o cenário: o vínculo antigo encerrou na troca")
        dados = titular.sudo()._gz_desfazer_dados()
        self.assertIn("mudou de cooperativa", dados["erro"])
