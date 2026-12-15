# -*- coding: utf-8 -*-
"""Obra ARQ, F3 etapa 2 — E3, a ponte dos termos: o efeito do termo assinado passa pelo motor de
família (`gz.clinica.familia.efetivar` com `Ator.termo`).

Vermelhos contra `c39c2a5` (antes da ponte):
* `test_sair_pelo_proprio_gera_o_termo_e_sai_na_assinatura` e `test_virar_titular_…`: o motor
  recusava `sem_modulo_termos` ("o módulo dos termos não está instalado") com este módulo instalado;
* `test_excluir_pelo_motor_sai_na_assinatura_com_o_canal_termo`: a saída gravada pelo efeito do
  termo não passava pelo motor (o evento sem o canal "termo");
* `test_termo_de_inclusao_reaplicado_faz_uma_vez`: o termo de inclusão não passava pelo motor (sem
  a chave "termo:<termo>:<vínculo>");
* `test_concorrencia_no_efeito_sobe` (ODO-2): o erro de concorrência virava "falhou";
* `test_incluir_sem_pedido_nao_fala_em_modulo_dos_termos`: a recusa dizia "o módulo dos termos não
  está instalado".
Guarda: `test_dependente_que_mudou_de_familia_nao_sai_pelo_termo_velho` (a família nova não é
tocada). Rodar: --test-tags gz_f3_e3
"""
import base64
import io

import psycopg2.errors
from PIL import Image

from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.models.familia_ator import Ator
from odoo.addons.gz_clinica.tests import fabrica
from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_termos import _ligar_termos


def _papel():
    saida = io.BytesIO()
    Image.new("RGB", (40, 60), (230, 228, 220)).save(saida, format="JPEG")
    return saida.getvalue()


@tagged("post_install", "-at_install", "gz_f3", "gz_f3_e3")
class TestF3E3PonteDosTermos(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        cls.convenio = fabrica.convenio(cls.env, "Convênio F3 E3", 30.0, 15.0)
        cls.plano = fabrica.plano(cls.env, cls.convenio, "Plano F3 E3", trocas_max=3,
                                  trocas_periodo_meses=12)
        cls.Familia = cls.env["gz.clinica.familia"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.papel = _papel()
        cls.recepcao = new_test_user(cls.env, login="f3_e3_recepcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.n = 0

    def _familia(self, n=1):
        type(self).n += 1
        fam = fabrica.familia(self.env, n_dependentes=0, convenio=self.convenio, plano=self.plano,
                              nome="F3 E3 %02d" % self.n)
        # a adesão já saiu da fila: o termo de inclusão de quem entrar depois é próprio
        self.env["gz.contrato"].sudo().search([("vinculo_id", "=", fam.vinculo.id)]).write(
            {"envio_pendente": False})
        deps = self.env["gz.clinica.paciente.convenio"]
        for i in range(n):
            pessoa = fabrica.pessoa(self.env, "Dependente %d F3 E3 %02d" % (i + 1, self.n),
                                    vat=fabrica.cpf(915300000 + self.n * 10 + i))
            deps |= fabrica.dependente(self.env, fam.vinculo, pessoa=pessoa)
        return fam, deps

    def _pedir(self, acao, vinculo, dados=None):
        familia, ator = self.Familia.with_user(self.recepcao), Ator.interno(self.recepcao)
        previa = familia.previa(acao, vinculo, ator, dados or {})
        self.assertTrue(previa["pode"], previa["recusa"])
        resultado = familia.efetivar(acao, vinculo, ator, dados or {},
                                          versao=previa["versao"], chave=previa["chave"])
        self.assertTrue(resultado["ok"], resultado["recusa"])
        self.assertEqual(resultado["etapa"], "termo")
        termo = self.env["gz.contrato"].browse(resultado["termo_ids"])
        self.assertTrue(termo, "o termo para assinar nasceu")
        return termo

    def _assinar(self, termo):
        termo.sudo()._gz_assinar_em_papel(self.papel, "termo assinado.jpg")
        self.assertEqual(termo.estado, "assinado")

    def _saida(self, vinculo):
        return self.Evento.search([("vinculo_id", "=", vinculo.id), ("tipo", "=", "exclusao")])

    # ── a saída assinada pelo próprio dependente (sem a Gestão de Contratos também) ──
    def test_sair_pelo_proprio_gera_o_termo_e_sai_na_assinatura(self):
        fam, dep = self._familia()
        termo = self._pedir("sair_proprio", dep)
        self.assertEqual(termo.parte_ids.filtered(lambda p: p.papel == "contratante").partner_id,
                         dep.paciente_id, "quem assina é o próprio dependente (Q49)")
        self.assertTrue(dep.ativo, "até assinar, nada muda")
        self._assinar(termo)
        self.assertEqual(termo.efeito_estado, "executado", termo.efeito_mensagem)
        self.assertFalse(dep.ativo)
        saida = self._saida(dep)
        self.assertEqual(saida.canal, "termo")
        self.assertTrue(saida.gz_sem_troca, "a pedido próprio não gasta troca")

    def test_virar_titular_gera_o_termo_e_sai_na_assinatura(self):
        fam, dep = self._familia()
        termo = self._pedir("virar_titular", dep)
        self._assinar(termo)
        self.assertEqual(termo.efeito_estado, "executado", termo.efeito_mensagem)
        self.assertFalse(dep.ativo)
        self.assertEqual(self._saida(dep).canal, "termo")
        self.assertIn("próprio contrato", self._saida(dep).motivo)

    # ── a saída pedida pelo titular (ARQ-Q57) ──
    def test_excluir_pelo_motor_sai_na_assinatura_com_o_canal_termo(self):
        fam, deps = self._familia(n=2)
        termo = self._pedir("excluir", deps[0], {"motivo": "pedido do titular F3"})
        self.assertTrue(deps[0].ativo, "Q57: só sai quando o titular assinar")
        self._assinar(termo)
        self.assertEqual(termo.efeito_estado, "executado", termo.efeito_mensagem)
        self.assertFalse(deps[0].ativo)
        self.assertTrue(deps[1].ativo, "o termo só tira quem ele traz")
        saida = self._saida(deps[0])
        self.assertEqual(saida.canal, "termo")
        self.assertIn(termo.name, saida.motivo)

    def test_dependente_que_mudou_de_familia_nao_sai_pelo_termo_velho(self):
        """O termo só vale sobre a família dele: quem mudou de titular depois do termo não sai da
        família nova (o termo velho só registra)."""
        fam, dep = self._familia()
        outra, _deps = self._familia(n=0)
        termo = self._pedir("excluir", dep)
        novo = dep.gz_mudar_titular(outra.vinculo)
        # E5 (decisão R2): mudar de família encerra o termo de saída aberto dela — não há mais o
        # que assinar; a família nova não é tocada
        termo.invalidate_recordset()
        self.assertEqual(termo.estado, "cancelado", "R2: o termo de saída perdeu o sentido")
        self.assertTrue(novo.ativo, "a família nova não é tocada")
        self.assertFalse(self._saida(novo))

    # ── o termo de inclusão assinado ──
    def test_termo_de_inclusao_reaplicado_faz_uma_vez(self):
        fam, _deps = self._familia(n=0)
        dep = fabrica.dependente(self.env, fam.vinculo, nome="Inclusão F3 E3")
        termo = self.env["gz.contrato"].search([("dependente_vinculo_ids", "in", dep.ids),
                                                ("efeito", "=", "inclusao")], limit=1)
        self.assertTrue(termo, "cenário: o termo de inclusão nasceu")
        self._assinar(termo)
        self.assertEqual(termo.efeito_estado, "executado", termo.efeito_mensagem)
        # a assinatura chega de novo (a reexecução, outra requisição): o motor devolve o mesmo
        # resultado, sem refazer (a chave "termo:<termo>:<vínculo>")
        termo.sudo().with_context(gz_contrato_interno=True).write({"efeito_estado": "pendente"})
        resultados = termo._gz_motor_efeito_do_termo()
        self.assertEqual([r["repetido"] for r in resultados], [True])

    def test_incluir_sem_pedido_nao_fala_em_modulo_dos_termos(self):
        fam, _deps = self._familia(n=0)
        familia, ator = self.Familia.with_user(self.recepcao), Ator.interno(self.recepcao)
        dados = {"pessoas": [{"nome": "Pessoa Nova F3 E3"}]}
        previa = familia.previa("incluir", fam.vinculo, ator, dados)
        resultado = familia.efetivar("incluir", fam.vinculo, ator, dados,
                                          versao=previa["versao"], chave=previa["chave"])
        self.assertFalse(resultado["ok"])
        self.assertNotIn("módulo dos termos", resultado["recusa"]["texto"])
        if "gz.recepcao.editar" not in self.env:
            # sem o balcão (o dono do pedido), a recusa aponta o caminho; com ele, o incluir do
            # motor nasce do pedido do balcão (R1, E5) e a recusa é a da regra do pedido
            self.assertIn("pedido de inclusão", resultado["recusa"]["texto"])

    # ── ODO-2: a concorrência no efeito sobe (o Odoo repete), não vira "falhou" ──
    def test_concorrencia_no_efeito_sobe(self):
        fam, dep = self._familia()
        termo = self._pedir("sair_proprio", dep)

        def ocupada(*args, **kwargs):
            raise psycopg2.errors.SerializationFailure("família gravada por outro (teste)")

        self.patch(type(self.Familia), "efetivar", ocupada)
        with self.assertRaises(psycopg2.errors.SerializationFailure):
            self._assinar(termo)
