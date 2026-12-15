# -*- coding: utf-8 -*-
"""Obra 2011, onda 3, Tempo 3 — 3b e 3c (O3T3B; PLANO_O3 §2 "Trava de identidade (C10)", §3).

* 3b (ligado): a trava "dois de nome/nascimento/CPF completo = outra pessoa" é CUMULATIVA (o
  histórico de 12 meses dos eventos `aditivo`/`correcao` + agora) e vale no aditivo assinado, na
  prévia do núcleo e na ficha; a ficha REGISTRA (evento `correcao`, antes → depois) o que muda de
  quem tem vínculo ativo com histórico, e avisa antes de salvar;
* 3c (desligado por padrão): com `gz_clinica.identidade_exige_termo`, a ficha recusa nome, CPF e
  nascimento já preenchidos fora do aditivo ("Editar contrato"); o endereço segue livre.

Vermelhos no `o2_integra` 4ef0a89: a cumulativa (o 2º aditivo passava), o registro da ficha (não
havia evento), o parâmetro (a ficha gravava) e a marca forjada.
"""
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase

PARAM = "gz_clinica.identidade_exige_termo"


def _cpf(nove):
    """CPF válido (com os dígitos verificadores) a partir de 9 dígitos, formatado."""
    numeros = [int(c) for c in nove]
    for peso in (10, 11):
        soma = sum(n * (peso - i) for i, n in enumerate(numeros))
        resto = (soma * 10) % 11
        numeros.append(0 if resto == 10 else resto)
    s = "".join(map(str, numeros))
    return "%s.%s.%s-%s" % (s[:3], s[3:6], s[6:9], s[9:])


@tagged("post_install", "-at_install", "gz_o3t3b")
class TestO3T3BIdentidade(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa O3T3B", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família O3T3B", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "trocas_max": 20, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0})
        cls.recepcao = new_test_user(cls.env, login="o3t3b_recepcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor = new_test_user(cls.env, login="o3t3b_gestor",
                                   groups="base.group_user,gz_clinica.group_recepcao,"
                                          "gz_clinica.group_gestor")

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param(PARAM, False)
        self.titular = self._gz_paciente("Marta Souza O3T3B", vat=_cpf("617283940"),
                                         street="Rua Velha, 10", city="Criciúma",
                                         data_nascimento="1980-03-02")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "77123401",
            "data_adesao": self.hoje - relativedelta(months=3)})
        self.filha = self._gz_paciente("Luna Souza O3T3B", vat=_cpf("617283941"),
                                       data_nascimento="2010-05-10", gz_nome_mae="Marta Souza")
        self.v_dep = self.Vinculo.create({
            "paciente_id": self.filha.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": "77123401"})
        # a criança sem CPF (a FR15: CPF vazio não conta como documento trocado)
        self.bebe = self._gz_paciente("Theo Souza O3T3B", data_nascimento="2023-01-15")
        self.v_bebe = self.Vinculo.create({
            "paciente_id": self.bebe.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": "77123401"})

    # ── utilidades ───────────────────────────────────────────────────────────────────────────
    def _aditivo(self, dependente, valores):
        return self.v_tit.gz_aplicar_aditivo({
            "dependentes": {str(dependente.id): valores}, "rotulos": ["teste"]},
            evidencia="TADIT/O3T3B")

    def _correcoes(self, vinculo):
        return self.Evento.search([("vinculo_id", "=", vinculo.id), ("tipo", "=", "correcao")],
                                  order="id")

    def _exige(self, ligado=True):
        self.env["ir.config_parameter"].sudo().set_param(PARAM, ligado)

    # ── 3b: a trava cumulativa ───────────────────────────────────────────────────────────────
    def test_tres_aditivos_seguidos_nao_trocam_a_pessoa(self):
        """SEG-7: um campo por aditivo não troca a pessoa aos poucos. O nome (aditivo 1) e depois o
        nascimento (aditivo 2) somam dois em 12 meses = outra pessoa: o 2º é recusado na
        assinatura, antes de gravar. A filiação (aditivo 3) não é identidade e passa."""
        self._aditivo(self.v_dep, {"name": "Luana Pereira O3T3B"})
        self.assertEqual(self.filha.name, "Luana Pereira O3T3B")
        with self.assertRaisesRegex(UserError, "OUTRA pessoa"):
            self._aditivo(self.v_dep, {"data_nascimento": "2011-07-20"})
        self.assertEqual(str(self.filha.data_nascimento), "2010-05-10", "nada foi gravado")
        self._aditivo(self.v_dep, {"gz_nome_mae": "Marta Souza Lima"})
        self.assertEqual(self.filha.gz_nome_mae, "Marta Souza Lima")
        # depois da janela de 12 meses, o nome antigo não conta mais
        self.env.cr.execute(
            "UPDATE gz_clinica_vinculo_evento SET data = data - interval '13 months' "
            "WHERE vinculo_id = %s AND tipo = 'aditivo'", (self.v_tit.id,))
        self.Evento.invalidate_model(["data"])
        self._aditivo(self.v_dep, {"data_nascimento": "2011-07-20"})
        self.assertEqual(str(self.filha.data_nascimento), "2011-07-20")

    def test_grafia_nao_conta_como_identidade(self):
        """Decisão (b): acento, maiúsculas e espaços no nome não são troca de identidade."""
        self._aditivo(self.v_dep, {"name": "LUNA  SOUZA o3t3b"})
        self._aditivo(self.v_dep, {"data_nascimento": "2010-05-11"})
        self.assertEqual(str(self.filha.data_nascimento), "2010-05-11")

    def test_crianca_ganha_cpf_continua_correcao(self):
        """A criança sem CPF que ganha o CPF não trocou de documento (FR15): depois disso, o nome é
        uma correção só. O nascimento em seguida soma dois (nome + nascimento) = outra pessoa."""
        cpf = _cpf("617283942")
        self._aditivo(self.v_bebe, {"vat": cpf})
        self.assertEqual(self.bebe.vat, cpf)
        self._aditivo(self.v_bebe, {"name": "Theodoro Souza O3T3B"})
        self.assertEqual(self.bebe.name, "Theodoro Souza O3T3B")
        with self.assertRaisesRegex(UserError, "OUTRA pessoa"):
            self._aditivo(self.v_bebe, {"data_nascimento": "2023-02-15"})

    def test_previa_do_nucleo_soma_o_historico(self):
        """A prévia do "Editar contrato" pelo núcleo já recusa (antes da assinatura)."""
        self._aditivo(self.v_dep, {"name": "Luana Pereira O3T3B"})
        previa = self.v_tit._gz_previa_alteracao({
            "dependentes": {str(self.v_dep.id): {"data_nascimento": "2011-07-20"}}})
        self.assertIn("OUTRA pessoa", previa["erro"])
        self.assertIn("Pôr outra pessoa no lugar", previa["erro"])
        # a filiação continua uma correção
        previa = self.v_tit._gz_previa_alteracao({
            "dependentes": {str(self.v_dep.id): {"gz_nome_mae": "Marta Souza Lima"}}})
        self.assertFalse(previa["erro"])
        self.assertEqual(self.v_tit._gz_identidade_historico(self.filha),
                         {self.filha.id: {"name"}})

    # ── 3b: a ficha registra e avisa ─────────────────────────────────────────────────────────
    def test_ficha_registra_antes_depois(self):
        estado = self.env.ref("base.state_br_sc")
        self.titular.with_user(self.recepcao).write({
            "name": "Marta Souza Lima O3T3B", "street": "Rua Nova, 120", "state_id": estado.id,
            "city": "Criciúma"})
        evento = self._correcoes(self.v_tit)
        self.assertEqual(len(evento), 1)
        self.assertEqual(evento.usuario_id, self.recepcao, "quem corrigiu fica no evento")
        self.assertIn("ficha", evento.motivo)
        self.assertCountEqual(evento.gz_mudancas, [
            {"paciente_id": self.titular.id, "campo": "name", "antes": "Marta Souza O3T3B",
             "depois": "Marta Souza Lima O3T3B"},
            {"paciente_id": self.titular.id, "campo": "street", "antes": "Rua Velha, 10",
             "depois": "Rua Nova, 120"},
            {"paciente_id": self.titular.id, "campo": "state_id", "antes": None,
             "depois": estado.id}], "só o que mudou (a cidade igual fica de fora)")
        # dependente: a identidade conta; o endereço dele não está no termo
        self.filha.with_user(self.recepcao).write({"data_nascimento": "2010-05-12",
                                                   "street": "Rua X, 1"})
        self.assertEqual(self._correcoes(self.v_dep).gz_mudancas, [
            {"paciente_id": self.filha.id, "campo": "data_nascimento", "antes": "2010-05-10",
             "depois": "2010-05-12"}])
        # nada muda de fato (o mesmo nome, outros espaços) / quem não tem contrato: sem evento
        self.titular.with_user(self.recepcao).write({"name": "Marta  Souza Lima O3T3B "})
        self.assertEqual(len(self._correcoes(self.v_tit)), 1)
        avulso = self._gz_paciente("Paciente Avulso O3T3B")
        avulso.write({"name": "Paciente Avulso Lima O3T3B"})
        self.assertFalse(self.Evento.search([("paciente_id", "=", avulso.id)]))
        # o aditivo é caminho de sistema: o evento dele é o "aditivo", sem "correcao" a mais
        self._aditivo(self.v_dep, {"gz_nome_mae": "Marta Souza Lima"})
        self.v_tit.gz_aplicar_aditivo({"titular": {"street": "Rua Três, 3"}})
        self.assertEqual(len(self._correcoes(self.v_tit)), 1)
        self.assertEqual(len(self._correcoes(self.v_dep)), 1)

    def test_ficha_soma_ao_historico(self):
        """A ficha também é cumulativa: o nome pela ficha (registrado) e depois o nascimento pela
        ficha = outra pessoa (recepção). O gestor corrige (com registro)."""
        self.filha.with_user(self.recepcao).write({"name": "Luana Pereira O3T3B"})
        with self.assertRaisesRegex(UserError, "OUTRA pessoa"):
            self.filha.with_user(self.recepcao).write({"data_nascimento": "2011-07-20"})
        with self.assertRaisesRegex(UserError, "OUTRA pessoa"):
            self.filha.with_user(self.recepcao).write({"vat": _cpf("617283943")})
        self.filha.with_user(self.gestor).write({"data_nascimento": "2011-07-20"})
        self.assertEqual(len(self._correcoes(self.v_dep)), 2)
        # o histórico da ficha vale para o aditivo seguinte
        with self.assertRaisesRegex(UserError, "OUTRA pessoa"):
            self._aditivo(self.v_dep, {"vat": _cpf("617283943")})

    def test_ficha_avisa_antes_de_salvar(self):
        def ficha(pessoa, **mudou):
            # o formulário manda todos os campos (o `new` não lê do `origin` o que falta)
            valores = {"name": pessoa.name, "vat": pessoa.vat,
                       "data_nascimento": pessoa.data_nascimento, "street": pessoa.street}
            return self.env["res.partner"].new(dict(valores, **mudou), origin=pessoa) \
                ._onchange_gz_identidade_no_termo()
        aviso = ficha(self.filha, name="Luana O3T3B")
        self.assertIn("Editar contrato", aviso["warning"]["message"])
        self.assertIn("Editar contrato", ficha(self.filha, data_nascimento="2010-01-01")[
            "warning"]["message"])
        self.assertFalse(ficha(self.filha, street="Rua Y"), "o endereço não avisa")
        avulso = self._gz_paciente("Paciente Avulso O3T3B")
        self.assertFalse(ficha(avulso, name="Outro"), "quem não tem contrato não é avisado")

    # ── 3c: o parâmetro ──────────────────────────────────────────────────────────────────────
    def test_parametro_nasce_desligado_e_aparece_nas_definicoes(self):
        self.env["ir.config_parameter"].sudo().search([("key", "=", PARAM)]).unlink()
        definicoes = self.env["res.config.settings"].create({})
        self.assertFalse(definicoes.gz_identidade_exige_termo)
        definicoes.gz_identidade_exige_termo = True
        definicoes.execute()
        self.assertTrue(self.env["ir.config_parameter"].sudo().get_param(PARAM))
        with self.assertRaisesRegex(UserError, "Editar contrato"):
            self.filha.with_user(self.recepcao).write({"name": "Luana O3T3B"})

    def test_ficha_recusa_nome_com_parametro(self):
        # desligado: grava e registra
        self.filha.with_user(self.recepcao).write({"name": "Luana Souza O3T3B"})
        self.assertEqual(len(self._correcoes(self.v_dep)), 1)
        self._exige()
        for pessoa, vals in ((self.titular, {"name": "Luna Pereira O3T3B"}),
                             (self.titular, {"data_nascimento": "1980-06-10"}),
                             (self.filha, {"vat": _cpf("617283944")})):
            with self.subTest(vals=vals), self.assertRaisesRegex(UserError, "Editar contrato"):
                pessoa.with_user(self.recepcao).write(vals)
        self.assertEqual(self.titular.name, "Marta Souza O3T3B")
        # livres, com registro: o endereço do titular, a grafia, o CPF que faltava
        self.titular.with_user(self.recepcao).write({"street": "Rua Nova, 1"})
        self.titular.with_user(self.recepcao).write({"name": "MARTA SOUZA o3t3b"})
        self.bebe.with_user(self.recepcao).write({"vat": _cpf("617283945")})
        self.assertEqual(len(self._correcoes(self.v_tit)), 2)
        self.assertEqual(len(self._correcoes(self.v_bebe)), 1)
        # o gestor corrige (é a porta do "fale com o gestor"), com registro
        self.titular.with_user(self.gestor).write({"name": "Marta Lima O3T3B"})
        self.assertEqual(self.titular.name, "Marta Lima O3T3B")
        self.assertEqual(len(self._correcoes(self.v_tit)), 3)
        # o aditivo continua sendo o caminho
        self.v_tit.gz_aplicar_aditivo({"titular": {"name": "Marta Lima Souza O3T3B"}})
        self.assertEqual(self.titular.name, "Marta Lima Souza O3T3B")

    def test_aprovacao_da_adesao_nao_e_barrada(self):
        """O pedido em aprovação (vínculo desligado, aguardando — sem contrato ativo com histórico)
        recebe os dados do pedido mesmo com o parâmetro ligado; e completar o que estava vazio de
        quem já tem contrato (a aprovação só preenche o que falta) também passa."""
        self._exige()
        novo = self._gz_paciente("Carlos Dias O3T3B", vat=_cpf("617283946"))
        pedido = self.Vinculo.sudo().create({
            "paciente_id": novo.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "titular", "numero_identificacao": "77123499",
            "ativo": False, "aguardando_aprovacao": True})
        novo.with_user(self.recepcao).write({"name": "Carlos Dias Neto O3T3B",
                                             "data_nascimento": "1990-01-01"})
        self.assertEqual(novo.name, "Carlos Dias Neto O3T3B")
        self.assertFalse(self._correcoes(pedido))
        sem_nascimento = self._gz_paciente("Lia Souza O3T3B", vat=_cpf("617283947"),
                                            data_nascimento=False)
        v_lia = self.Vinculo.create({
            "paciente_id": sem_nascimento.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": "77123401"})
        sem_nascimento.with_user(self.recepcao).write({"data_nascimento": "2012-02-02"})
        self.assertEqual(str(sem_nascimento.data_nascimento), "2012-02-02")
        self.assertEqual(len(self._correcoes(v_lia)), 1, "completar fica registrado")

    def test_rpc_nao_forja_marca(self):
        """As marcas de sistema são do SERVIDOR: a mesma chave mandada pelo cliente (RPC) não pula
        nem a recusa nem o registro."""
        forjadas = {"gz_aditivo": True, "gz_dado_livre": "1", "gz_transferencia": True,
                    "install_mode": True}
        # 3b: o registro não é pulado
        self.titular.with_user(self.recepcao).with_context(**forjadas).write(
            {"street": "Rua Forjada, 1"})
        self.assertEqual(len(self._correcoes(self.v_tit)), 1)
        # 3b: a cumulativa não é pulada
        self.filha.with_user(self.recepcao).write({"name": "Luana Pereira O3T3B"})
        with self.assertRaisesRegex(UserError, "OUTRA pessoa"):
            self.filha.with_user(self.recepcao).with_context(**forjadas).write(
                {"data_nascimento": "2011-07-20"})
        # 3c: a recusa não é pulada
        self._exige()
        for chave, valor in forjadas.items():
            with self.subTest(marca=chave), self.assertRaisesRegex(UserError, "Editar contrato"):
                self.titular.with_user(self.recepcao).with_context(**{chave: valor}).write(
                    {"name": "Outra Pessoa O3T3B"})
        self.assertEqual(self.titular.name, "Marta Souza O3T3B")
