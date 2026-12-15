# -*- coding: utf-8 -*-
"""Plano comercial — cenários reais de uma família (22/09/2026).

Rodar: --test-tags gz_plano
"""
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .comum import GzClinicaTestCase
from .comum import docs_da_transferencia, marca_do_servidor


@tagged("post_install", "-at_install", "gz_plano")
class TestPlanoComercial(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (plano)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 36.0,
            "valor_dependente": 18.0})
        produto = cls.env["product.product"].create(
            {"name": "Eletro (plano)", "type": "service",
             "list_price": 100.0})
        cls.eletro = cls.env["gz.clinica.procedimento"].create({
            "name": "Eletro (plano)", "tipo": "medico", "valor": 100.0,
            "product_id": produto.id})
        cls.env["gz.clinica.convenio.coparticipacao"].create({
            "convenio_id": cls.convenio.id, "procedimento_id": cls.eletro.id,
            "tipo_valor": "valor_fixo", "valor_associado": 35.0})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família 12 meses", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "proporcional", "multa_percentual": 100.0,
            "trocas_max": 1, "trocas_periodo_meses": 12,
            "quarentena_reinclusao_dias": 180,
            "prazo_ids": [(0, 0, {"dias": 30, "descricao": "Exames",
                                  "procedimento_ids": [(6, 0, [cls.eletro.id])]})],
        })

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente("Pai (titular)")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-FAM",
            "data_adesao": self.hoje - relativedelta(months=3)})
        # A multa exige aceite registrado (23/09/2026): como a recepção faz.
        self.v_tit.gz_registrar_aceite("presencial", "termo de teste")

    def _dep(self, nome, **extra):
        pessoa = self._gz_paciente(nome, **extra)
        return self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente",
            "titular_id": self.titular.id, "numero_identificacao": "UC-FAM"})

    # ── Incluir pagando é livre; trocar é limitado ─────────────────
    def test_incluir_a_mais_e_livre(self):
        for nome in ("Mãe", "Filho", "Avó"):
            v = self._dep(nome)
            self.assertFalse(v.evento_ids.filtered("eh_troca"))

    def test_trocar_o_filho_pela_avo_e_depois_pelo_tio(self):
        """O cenário: pai, mãe e filho; dois meses depois o filho sai e a
        avó entra; depois a avó sai e o tio entra."""
        filho = self._dep("Filho")
        filho.ativo = False
        avo = self._dep("Avó")
        self.assertTrue(avo.evento_ids.filtered(
            lambda e: e.tipo == "inclusao").eh_troca)
        avo.ativo = False
        with self.assertRaisesRegex(UserError, "substitui"):
            self._dep("Tio")

    def test_vaivem_barrado_pela_quarentena(self):
        filho = self._dep("Filho")
        filho.ativo = False
        with self.assertRaisesRegex(UserError, "só pode voltar"):
            filho.ativo = True

    # ── Prazo para uso do desconto, por pessoa ────────────────────
    def test_prazo_conta_da_adesao_de_cada_pessoa(self):
        Copart = self.env["gz.clinica.convenio.coparticipacao"]
        self.assertEqual(Copart.gz_preco_para(
            self.titular, self.eletro)["valor_associado"], 35.0)
        novo = self._dep("Recém-chegada")
        preco = Copart.gz_preco_para(novo.paciente_id, self.eletro)
        self.assertEqual(preco["valor_associado"], 100.0,
                         "Durante o prazo: preço particular, sem bloqueio")
        self.assertEqual(preco["disponivel_em"],
                         self.hoje + relativedelta(days=30))

    # ── Permanência e cancelamento ────────────────────────────────
    def test_multa_proporcional_aos_meses_restantes(self):
        multa, restantes = self.v_tit.gz_calcular_multa()
        self.assertEqual(restantes, 9)
        self.assertEqual(multa, 36.0 * 9)

    def test_cancelar_leva_a_familia_e_registra_a_multa(self):
        dep = self._dep("Mãe")
        self.v_tit.gz_cancelar_contrato("Mudou de cidade")
        self.assertFalse(self.v_tit.ativo)
        self.assertFalse(dep.ativo)
        multa = self.v_tit.evento_ids.filtered(lambda e: e.tipo == "multa")
        self.assertTrue(multa)

    # ── Transferência de titularidade ─────────────────────────────
    def test_falecimento_do_titular_a_familia_continua(self):
        esposa = self._dep("Esposa")
        filho = self._dep("Filho")
        self.v_tit.gz_transferir_titularidade(esposa, "sai", "Falecimento",
                                              **docs_da_transferencia())
        self.assertTrue(esposa.ativo)
        self.assertEqual(esposa.tipo_titularidade, "titular")
        self.assertTrue(filho.ativo)
        self.assertEqual(filho.titular_id, esposa.paciente_id)
        self.assertEqual(esposa.data_inicio_contrato,
                         self.v_tit.data_inicio_contrato,
                         "A família não ganha fidelidade nova")
        self.assertFalse(self.v_tit.ativo)

    # ── Plano congelado ───────────────────────────────────────────
    def test_regra_de_quem_aderiu_nao_muda(self):
        with self.assertRaises(UserError):
            self.plano.permanencia_meses = 24
        self.plano.action_nova_versao()
        self.assertEqual(self.v_tit.plano_id, self.plano)

    # ── Brechas fechadas na auditoria de 22/09/2026 ───────────────
    def test_desligar_titular_na_lista_tambem_cobra_multa(self):
        """O caminho curto (Ativo = False) saía sem multa."""
        self._dep("Mãe")
        self.v_tit.ativo = False
        multa = self.v_tit.evento_ids.filtered(lambda e: e.tipo == "multa")
        self.assertEqual(multa.valor, (36.0 + 18.0) * 9,
                         "Base calculada ANTES de a família ficar inativa")

    def test_dependente_entra_no_plano_da_familia(self):
        acao = self.plano.action_nova_versao()
        nova = self.env["gz.clinica.plano.comercial"].browse(acao["res_id"])
        nova.with_context(gz_plano_sem_versao=marca_do_servidor()).trocas_max = 5
        dep = self._dep("Filho")
        self.assertEqual(dep.plano_id, self.plano,
                         "A família aderiu na versão 1 e continua nela")

    def test_recepcao_nao_retroage_a_adesao(self):
        usuario = self.env["res.users"].create({
            "name": "Recepção (teste)", "login": "recepcao_plano_teste",
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("gz_clinica.group_recepcao").id])]})
        pessoa = self._gz_paciente("Avó retroativa")
        with self.assertRaisesRegex(UserError, "administrador do sistema"):
            self.Vinculo.with_user(usuario).create({
                "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
                "tipo_titularidade": "dependente",
                "titular_id": self.titular.id,
                "numero_identificacao": "UC-FAM",
                "data_adesao": self.hoje - relativedelta(years=1)})

    def test_administrador_da_clinica_tambem_nao_retroage(self):
        """Só o admin do Odoo. O 'Administrador da Clínica' é atribuível
        por perfil configurável — não pode destravar operação sensível."""
        usuario = self.env["res.users"].create({
            "name": "Adm. clínica (teste)", "login": "gestor_plano_teste",
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("gz_clinica.group_recepcao").id,
                self.env.ref("gz_clinica.group_gestor").id])]})
        self.assertFalse(usuario.has_group("base.group_system"))
        pessoa = self._gz_paciente("Avó do gestor")
        with self.assertRaisesRegex(UserError, "administrador do sistema"):
            self.Vinculo.with_user(usuario).create({
                "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
                "tipo_titularidade": "dependente",
                "titular_id": self.titular.id,
                "numero_identificacao": "UC-FAM",
                "data_adesao": self.hoje - relativedelta(years=1)})

    def test_administrador_da_clinica_nao_altera_o_plano(self):
        usuario = self.env["res.users"].create({
            "name": "Adm. clínica 2 (teste)", "login": "gestor_plano_teste2",
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("gz_clinica.group_gestor").id])]})
        with self.assertRaises(AccessError):
            self.env["gz.clinica.plano.comercial"].with_user(usuario).create(
                {"name": "Plano do gestor", "convenio_id": self.convenio.id})

    def test_titularidade_nao_muda_por_edicao(self):
        """A extensão de recepção transformava dependente em titular."""
        dep = self._dep("Filho")
        with self.assertRaisesRegex(UserError, "não muda por edição"):
            dep.write({"tipo_titularidade": "titular", "titular_id": False})

    def test_readesao_traz_a_familia_de_volta(self):
        """Decisão 23/09: a readesão é contrato novo. D6 (onda 1, 24/11/2026): em LINHA NOVA — a
        cancelada não é religada pela lista. Quem saiu no cancelamento volta sem esbarrar em
        quarentena."""
        dep = self._dep("Esposa")
        self.v_tit.gz_cancelar_contrato("Mudou de cidade")
        with self.assertRaisesRegex(UserError, "Contrato novo"):
            self.v_tit.ativo = True
        novo = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-FAM"})
        self.assertEqual(novo.data_inicio_contrato, self.hoje)
        self.assertTrue(novo.evento_ids.filtered(lambda e: e.tipo == "adesao"))
        dep.ativo = True
        self.assertTrue(dep.ativo)
        self.assertEqual(novo.gz_permanencia_ate,
                         self.hoje + relativedelta(months=12),
                         "Permanência recomeça na readesão")
        self.assertEqual(novo.aceite_estado, "pendente",
                         "Contrato novo pede aceite novo")
        self.assertFalse(self.v_tit.ativo)
        self.assertEqual(self.v_tit.aceite_estado, "aceito",
                         "o aceite do contrato anterior fica como estava")

    def test_troca_e_troca_qualquer_que_seja_o_motivo(self):
        """Decisão 23/09: saída por idade, falecimento ou vontade — a
        substituição conta igual no limite."""
        filho = self._dep("Filho")
        filho.with_context(gz_motivo="Falecimento").ativo = False
        self._dep("Sobrinho")
        segundo = self._dep("Tia")
        segundo.ativo = False
        with self.assertRaisesRegex(UserError, "substitui"):
            self._dep("Primo")

    def test_trocar_a_pessoa_do_vinculo_e_recusado(self):
        dep = self._dep("Filho")
        outra = self._gz_paciente("Avó por baixo")
        with self.assertRaisesRegex(UserError, "Não se troca a pessoa"):
            dep.paciente_id = outra

    def test_prazo_nao_se_cria_direto_em_plano_usado(self):
        with self.assertRaisesRegex(UserError, "nova versão"):
            self.env["gz.clinica.plano.prazo"].create(
                {"plano_id": self.plano.id, "dias": 1, "aplica_todos": True})

    # ── Idade máxima (desligada na cooperativa, pronta para outros) ─
    def test_idade_maxima_encerra_quando_configurado(self):
        outro = self.env["res.partner"].create({
            "name": "Outro convênio", "is_company": True,
            "is_convenio": True})
        self.env["gz.clinica.plano.comercial"].create({
            "name": "Com idade", "convenio_id": outro.id,
            "vigencia_inicio": "2020-01-01", "idade_max_dependente": 24,
            "acao_idade": "saida"})
        tit = self._gz_paciente("Titular outro")
        self.Vinculo.create({"paciente_id": tit.id, "convenio_id": outro.id,
                             "numero_identificacao": "C-1"})
        filho = self._gz_paciente(
            "Filho 25 anos",
            data_nascimento=self.hoje - relativedelta(years=25))
        vf = self.Vinculo.create({
            "paciente_id": filho.id, "convenio_id": outro.id,
            "tipo_titularidade": "dependente", "titular_id": tit.id,
            "numero_identificacao": "C-1"})
        self.Vinculo._cron_gz_idade_dependentes()
        self.assertFalse(vf.ativo)


@tagged("post_install", "-at_install", "gz_plano", "gz_limites")
class TestLimitesUso(GzClinicaTestCase):
    """Teto de incluídos, consultas futuras e faltas (22/09/2026)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.gz_validar_agenda_profissional = False
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (limites)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 36.0})
        produto = cls.env["product.product"].create(
            {"name": "Consulta (limites)", "type": "service",
             "list_price": 150.0})
        cls.consulta_proc = cls.env["gz.clinica.procedimento"].create({
            "name": "Consulta (limites)", "tipo": "medico", "valor": 150.0,
            "product_id": produto.id})
        cls.env["gz.clinica.convenio.coparticipacao"].create({
            "convenio_id": cls.convenio.id,
            "procedimento_id": cls.consulta_proc.id, "tipo_valor": "incluido"})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Com limites", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "teto_incluidos_mes": 1,
            "consultas_futuras_max": 1, "faltas_max": 2,
            "faltas_periodo_dias": 90})
        cls.paciente = cls._gz_paciente("Associado com limites")
        cls.Vinculo.create({
            "paciente_id": cls.paciente.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "UC-LIM"})
        cls.medico = cls.env["hr.employee"].create(
            {"name": "Dr. Limites", "is_profissional_saude": True})
        cls.portal = cls.env["res.users"].create({
            "name": "Portal limites", "login": "portal_limites_teste",
            "group_ids": [(6, 0, [cls.env.ref("base.group_portal").id])]})

    def _consulta(self, dias, **extra):
        vals = {"paciente_id": self.paciente.id,
                "profissional_id": self.medico.id,
                "data_hora": fields.Datetime.add(fields.Datetime.now(),
                                                 days=dias, hours=dias),
                "duracao_minutos": 30}
        vals.update(extra)
        return vals

    def _pelo_portal(self, vals):
        # Como o controlador: usuário do portal, com sudo.
        return self.env["gz.clinica.consulta"].with_user(
            self.portal).sudo().create(vals)

    def test_teto_de_incluidos_no_mes_vira_preco_particular(self):
        consulta = self.env["gz.clinica.consulta"].create(self._consulta(0))
        Linha = self.env["gz.clinica.consulta.procedimento"]
        primeira = Linha.create({"consulta_id": consulta.id,
                                 "procedimento_id": self.consulta_proc.id})
        self.assertEqual(primeira.valor_associado, 0.0)
        preco = self.env["gz.clinica.convenio.coparticipacao"].gz_preco_para(
            self.paciente, self.consulta_proc)
        self.assertEqual(preco["valor_associado"], 150.0,
                         "Acima do teto: preço particular, sem bloqueio")
        self.assertIn("Teto", preco["texto"])

    def test_portal_respeita_consultas_futuras(self):
        self._pelo_portal(self._consulta(5))
        with self.assertRaisesRegex(UserError, "limite do seu plano"):
            self._pelo_portal(self._consulta(6))

    def test_recepcao_marca_alem_do_limite(self):
        self._pelo_portal(self._consulta(5))
        self.assertTrue(self.env["gz.clinica.consulta"].create(
            self._consulta(6)), "A recepção julga o caso; só vê o aviso")

    def test_faltas_suspendem_o_portal(self):
        for dias in (-10, -20):
            self.env["gz.clinica.consulta"].create(
                self._consulta(dias, estado="falta"))
        with self.assertRaisesRegex(UserError, "suspenso"):
            self._pelo_portal(self._consulta(5))
        self.assertEqual(self.paciente.gz_contrato_alerta_nivel, "danger")
