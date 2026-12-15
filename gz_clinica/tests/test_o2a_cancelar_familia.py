# -*- coding: utf-8 -*-
"""Obra 2011 (ciclo do contrato), onda 2, tarefa O2A — cancelar o titular fecha tudo o que estava
aberto (C7/BUG-04), as consultas marcadas (D3) e "o que vai acontecer" (S2).

* **C7 / BUG-04.** A cascata do cancelamento desligava só os dependentes ATIVOS: quem estava
  "aguardando aprovação" continuava aguardando (contava no limite da família e voltava numa
  readesão). Agora é SOLTO por qualquer caminho (assistente, lista/remessa), e fica livre: pode
  entrar como dependente de outro titular ou virar titular. A situação computada
  `gz_situacao_familia` diz "sem titular".
* **D3.** As consultas marcadas (futuras) de quem perde o convênio passam a particular (o padrão)
  ou são desmarcadas, conforme a escolha gravada no cancelamento.
* **S2.** O assistente "Cancelar contrato" mostra o texto calculado no servidor antes do Sim/Não.

Vermelho contra o main 64d70ca: o pendente continuava aguardando, as consultas continuavam pelo
convênio, o assistente não tinha a prévia nem as consultas, e a lista deixava desligar o titular.

Rodar: --test-tags gz_o2a
"""
from lxml import etree

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase


def _cpf(numero):
    """CPF válido (fictício) a partir de 9 dígitos — a família dos testes tem CPF."""
    digitos = [int(c) for c in "%09d" % (numero % 10 ** 9)]
    for _volta in range(2):
        peso = len(digitos) + 1
        resto = sum(d * (peso - i) for i, d in enumerate(digitos)) % 11
        digitos.append(0 if resto < 2 else 11 - resto)
    texto = "".join(str(d) for d in digitos)
    return "%s.%s.%s-%s" % (texto[:3], texto[3:6], texto[6:9], texto[9:])


class _FamiliaO2a(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa O2A", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.outro_convenio = cls.env["res.partner"].create({
            "name": "Outro convênio O2A", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 30.0, "valor_dependente": 15.0})
        # quarentena e trocas APERTADAS: entrar noutra família não pode esbarrar nelas
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família O2A com multa", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "fixa", "multa_valor_fixo": 150.0, "dependentes_max": 5,
            "trocas_max": 0, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 60})
        cls.gestor = new_test_user(
            cls.env, login="o2a_gestor",
            groups="base.group_user,gz_clinica.group_gestor,base.group_partner_manager")
        cls.medico = cls._gz_profissional()
        cls.n = 0
        cls.horas = 0

    def _titular(self, dias_de_adesao=90, aceite=True):
        type(self).n += 1
        pessoa = self._gz_paciente("Titular O2A %02d" % self.n, vat=_cpf(452270000 + self.n))
        vinculo = self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-O2A-%02d" % self.n,
            "data_adesao": self.hoje - relativedelta(days=dias_de_adesao)})
        if aceite:
            vinculo.gz_registrar_aceite("presencial", "termo de teste O2A")
        return vinculo

    def _pessoa(self, nome):
        type(self).n += 1
        return self._gz_paciente("%s O2A %02d" % (nome, self.n), vat=_cpf(452280000 + self.n))

    def _dependente(self, v_tit, pessoa=None):
        pessoa = pessoa or self._pessoa("Dependente")
        return self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": v_tit.convenio_id.id,
            "tipo_titularidade": "dependente", "titular_id": v_tit.paciente_id.id,
            "numero_identificacao": v_tit.numero_identificacao})

    def _pendente(self, v_tit):
        """O dependente que o autoatendimento incluiu e AGUARDA a aprovação (o sistema grava)."""
        pessoa = self._pessoa("Pendente")
        return self.Vinculo.sudo().create({
            "paciente_id": pessoa.id, "convenio_id": v_tit.convenio_id.id,
            "tipo_titularidade": "dependente", "titular_id": v_tit.paciente_id.id,
            "numero_identificacao": v_tit.numero_identificacao,
            "ativo": False, "aguardando_aprovacao": True})

    def _consulta(self, paciente, dias=5, **extra):
        type(self).horas += 1
        return self.Consulta.create(dict({
            "paciente_id": paciente.id, "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.now() + relativedelta(days=dias, hours=self.horas)},
            **extra))


@tagged("post_install", "-at_install", "gz_o2a", "gz_o2a_familia")
class TestO2aSoltaPendentes(_FamiliaO2a):
    """C7 / BUG-04: nada da família fica pendurado — o pendente é solto e fica livre."""

    def test_cancelar_solta_quem_aguardava(self):
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        pend = self._pendente(v_tit)
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        self.assertFalse(dep.ativo, "a cascata de sempre")
        self.assertFalse(pend.ativo)
        self.assertFalse(pend.aguardando_aprovacao,
                         "quem aguardava aprovação é solto: deixa de aguardar")
        familia = self.Vinculo._gz_vinculos_familia(
            v_tit.paciente_id, v_tit.convenio_id, incluir_pendentes=True)
        self.assertFalse(familia, "nada pendurado na família cancelada")
        self.assertIn("contrato cancelado", " ".join(
            pend.paciente_id.message_ids.mapped("body")),
            "o motivo fica no cadastro de quem foi solto")

    def test_titular_desligado_pela_lista_ou_remessa_tambem_solta(self):
        """O caminho que não passa por `gz_cancelar_contrato` (a remessa, o RPC)."""
        v_tit = self._titular()
        pend = self._pendente(v_tit)
        v_tit.sudo().write({"ativo": False})
        self.assertFalse(pend.aguardando_aprovacao)

    def test_situacao_sem_titular_para_o_balcao(self):
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        pend = self._pendente(v_tit)
        self.assertEqual(dep.gz_situacao_familia, "ativo")
        self.assertEqual(pend.gz_situacao_familia, "aguardando")
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        for vinculo in dep | pend:
            vinculo.invalidate_recordset()
            self.assertEqual(vinculo.gz_situacao_familia, "sem_titular")
            self.assertEqual(
                vinculo.gz_situacao_familia_texto,
                "Sem titular — pode entrar como dependente de outro titular ou virar titular")
        self.assertEqual(v_tit.gz_situacao_familia, "inativo")

    def test_livre_entra_como_dependente_de_outro_titular_sem_quarentena_nem_troca(self):
        """Esclarecimento do dono (24/11): o dependente que saiu pela cascata fica LIVRE. A
        quarentena (60 dias) e as trocas (zero) do plano são da família ANTIGA: não barram."""
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        pend = self._pendente(v_tit)
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        outro = self._titular()
        novos = self.Vinculo.browse()
        for pessoa in (dep | pend).paciente_id:
            novos |= self._dependente(outro, pessoa=pessoa)
        self.assertTrue(all(novos.mapped("ativo")))
        inclusoes = novos.evento_ids.filtered(lambda e: e.tipo == "inclusao")
        self.assertEqual(len(inclusoes), 2)
        self.assertFalse(any(inclusoes.mapped("eh_troca")),
                         "entrar na família nova não conta como troca")
        for vinculo in dep | pend:
            vinculo.invalidate_recordset()
            self.assertEqual(vinculo.gz_situacao_familia, "inativo",
                             "já tem titular de novo: deixa de estar 'sem titular'")

    def test_livre_vira_titular(self):
        v_tit = self._titular()
        pend = self._pendente(v_tit)
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        proprio = self.Vinculo.create({
            "paciente_id": pend.paciente_id.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-O2A-PROPRIA-%02d" % self.n})
        self.assertTrue(proprio.ativo)

    def test_readesao_nao_traz_de_volta_o_pendente(self):
        """D6: a readesão é linha nova. O pendente da família antiga não volta a contar."""
        v_tit = self._titular()
        pend = self._pendente(v_tit)
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        novo = self.Vinculo.create({
            "paciente_id": v_tit.paciente_id.id, "convenio_id": self.convenio.id,
            "numero_identificacao": v_tit.numero_identificacao})
        familia = self.Vinculo._gz_vinculos_familia(
            novo.paciente_id, novo.convenio_id, incluir_pendentes=True)
        self.assertNotIn(pend, familia, "o pendente velho não conta no contrato novo")

    def test_aprovar_o_solto_depois_do_cancelamento_recusa(self):
        """A corrida cancelamento × aprovação (a trava da família é da onda 1): depois do
        cancelamento, ligar quem aguardava não deixa dependente ativo sem titular."""
        v_tit = self._titular()
        pend = self._pendente(v_tit)
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        with self.assertRaises(ValidationError):
            pend.sudo().write({"ativo": True})
        self.assertFalse(pend.ativo)


@tagged("post_install", "-at_install", "gz_o2a", "gz_o2a_consultas")
class TestO2aConsultasMarcadas(_FamiliaO2a):
    """D3: perdem o convênio, continuam pacientes — a escolha fica gravada em cada consulta."""

    def test_padrao_e_manter_como_particular(self):
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        c_tit = self._consulta(v_tit.paciente_id)
        c_dep = self._consulta(dep.paciente_id)
        self.assertEqual(c_tit.convenio_id, self.convenio, "o cenário: marcada pelo convênio")
        self.assertEqual(c_dep.convenio_id, self.convenio)
        particular = self._consulta(dep.paciente_id, convenio_id=False)
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        for consulta in c_tit | c_dep:
            self.assertEqual(consulta.estado, "agendada", "a consulta continua marcada")
            self.assertFalse(consulta.convenio_id, "passa a particular")
            self.assertFalse(consulta.gz_carteirinha_id)
            self.assertEqual(consulta.gz_saida_convenio_escolha, "particular")
            self.assertEqual(consulta.gz_saida_convenio_vinculo_id, v_tit)
        self.assertFalse(particular.gz_saida_convenio_escolha, "a particular não é tocada")

    def test_assistente_desmarca_a_escolhida(self):
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        manter = self._consulta(v_tit.paciente_id)
        desmarcar = self._consulta(dep.paciente_id)
        assistente = self.env["gz.clinica.contrato.cancelar.wizard"].with_user(
            self.gestor).create({"vinculo_id": v_tit.id, "motivo": "Mudou de cidade"})
        linhas = assistente.consulta_linha_ids
        self.assertEqual(linhas.consulta_id, manter | desmarcar)
        self.assertEqual(set(linhas.mapped("escolha")), {"particular"}, "o padrão")
        linhas.filtered(lambda l: l.consulta_id == desmarcar).escolha = "desmarcar"
        assistente.action_confirmar()
        self.assertFalse(v_tit.ativo)
        self.assertEqual(desmarcar.estado, "cancelada")
        self.assertEqual(desmarcar.gz_saida_convenio_escolha, "desmarcar")
        self.assertEqual(manter.estado, "agendada")
        self.assertEqual(manter.gz_saida_convenio_escolha, "particular")
        self.assertFalse(manter.convenio_id)

    def test_escolha_do_cliente_no_contexto_nao_desmarca(self):
        """A lista de ids que uma RPC mandaria no contexto não vale: só a do servidor."""
        v_tit = self._titular()
        consulta = self._consulta(v_tit.paciente_id)
        v_tit.with_context(gz_consultas_desmarcar=[consulta.id]).gz_cancelar_contrato(
            "Forjado")
        self.assertEqual(consulta.estado, "agendada")
        self.assertEqual(consulta.gz_saida_convenio_escolha, "particular")


@tagged("post_install", "-at_install", "gz_o2a", "gz_o2a_popup")
class TestO2aPopupCancelar(_FamiliaO2a):
    """S2: o "Cancelar contrato" mostra antes o texto calculado no servidor, com Sim/Não."""

    def test_texto_do_que_vai_acontecer(self):
        v_tit = self._titular()
        dep = self._dependente(v_tit)
        pend = self._pendente(v_tit)
        self._consulta(dep.paciente_id)
        assistente = self.env["gz.clinica.contrato.cancelar.wizard"].with_user(
            self.gestor).create({"vinculo_id": v_tit.id, "motivo": "Mudou de cidade"})
        texto = assistente.gz_resumo
        # os módulos instalados acrescentam o que é deles (ex.: o termo de adesão ainda por assinar,
        # na ponte dos termos): a contagem é a da lista que o servidor mostra
        abertos = v_tit.gz_previa_cancelamento()["abertos"]
        self.assertTrue(any(pend.paciente_id.name in frase for frase in abertos))
        self.assertEqual(texto, (
            "Contrato de %s encerra · saem junto 1 dependente(s): %s · multa R$ 150,00 · "
            "1 consulta(s) marcada(s) · pedidos abertos encerrados: %s") % (
            v_tit.paciente_id.name, dep.paciente_id.name, len(abertos)))
        self.assertIn(pend.paciente_id.name, assistente.gz_abertos)
        # "Não": o assistente aberto não grava nada
        self.assertTrue(v_tit.ativo)
        self.assertTrue(pend.aguardando_aprovacao)

    def test_sem_multa_diz_por_que(self):
        v_tit = self._titular(dias_de_adesao=2)
        previa = v_tit.gz_previa_cancelamento()
        self.assertEqual(previa["multa"], 0.0)
        self.assertIn("sem multa porque dentro dos 7 dias da desistência", previa["texto"])
        self.assertIn("nenhum dependente ativo sai junto", previa["texto"])
        sem_aceite = self._titular(aceite=False)
        self.assertIn("sem multa porque contrato sem aceite registrado",
                      sem_aceite.gz_previa_cancelamento()["texto"])

    def test_botoes_sim_e_nao(self):
        arch = self.env["gz.clinica.contrato.cancelar.wizard"].get_view(
            self.env.ref("gz_clinica.view_gz_contrato_cancelar_wizard").id, "form")["arch"]
        raiz = etree.fromstring(arch)
        botoes = [b.get("string") for b in raiz.iter("button")]
        self.assertIn("Sim, prosseguir", botoes)
        self.assertIn("Não", botoes)
        self.assertTrue(raiz.xpath("//field[@name='gz_resumo']"))

    def test_lista_do_convenio_nao_desliga_o_titular_mudo(self):
        """O "Ativo" do titular que já existe é só leitura na lista; o caminho é o botão
        "Cancelar contrato" (o assistente)."""
        vista = self.env["res.partner"].get_view(
            self.env.ref("gz_clinica.view_partner_form_paciente").id, "form")
        raiz = etree.fromstring(vista["arch"])
        ativo = raiz.xpath("//field[@name='convenio_ids']/list/field[@name='ativo']")
        self.assertTrue(ativo)
        # integração O2A+O2F: só leitura em toda linha que já existe (`readonly="id"`), o titular incluso
        self.assertIn(ativo[0].get("readonly"), ("id", "1", "True"))
        botao = raiz.xpath("//field[@name='convenio_ids']/list/"
                           "button[@name='action_gz_cancelar_contrato']")
        self.assertTrue(botao, "o botão 'Cancelar contrato' fica na linha do titular")
