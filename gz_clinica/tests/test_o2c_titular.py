# -*- coding: utf-8 -*-
"""O2C (onda 2 do ciclo do contrato, 24/11/2026): "um titular só" (D10), "Mudar de titular" (P2,
S8) e o dependente que vira titular (D4 a/b/c). Porte dos testes do `test_c10_srv6.py` do Odoo 20
(C10-SRV6), adaptados ao 19.

Vermelhos no main 64d70ca: a filha dependente da mãe no convênio A entrava (e era religada) como
dependente do pai no convênio B; não havia "Mudar de titular", nem a saída para ter o próprio
contrato sem gastar troca, nem o prazo herdado, nem o legado. Guardas (passam antes e depois): o
mesmo titular em dois convênios e "dependente numa, titular noutra".

Rodar: --test-tags gz_o2c
"""
import ast
import importlib.util
import pathlib
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, freeze_time, new_test_user, tagged

from .comum import GzClinicaTestCase

PASTA_MIGRACAO = pathlib.Path(__file__).parents[1] / "migrations" / "19.0.85.7.0"


def _cpf(nove):
    """CPF válido (com os dígitos verificadores) a partir de 9 dígitos, formatado."""
    numeros = [int(c) for c in nove]
    for peso in (10, 11):
        soma = sum(n * (peso - i) for i, n in enumerate(numeros))
        resto = (soma * 10) % 11
        numeros.append(0 if resto == 10 else resto)
    s = "".join(map(str, numeros))
    return "%s.%s.%s-%s" % (s[:3], s[3:6], s[6:9], s[9:])


def _migracao(nome):
    caminho = PASTA_MIGRACAO / nome
    spec = importlib.util.spec_from_file_location("gz_mig_o2c_" + nome.split("-")[0], caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


class _Pais(GzClinicaTestCase):
    """Mãe titular no convênio A, pai titular no convênio B, filha adulta (24 anos) dependente da
    mãe. Família da mãe: plano sem troca nenhuma (trocas_max 0) — qualquer saída que gastasse troca
    barraria a próxima substituição."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": False})
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        Partner = cls.env["res.partner"]
        cls.conv_a = Partner.create({"name": "Convênio A O2C", "is_company": True,
                                     "is_convenio": True, "valor_mensalidade": 30.0,
                                     "valor_dependente": 15.0})
        cls.conv_b = Partner.create({"name": "Convênio B O2C", "is_company": True,
                                     "is_convenio": True, "valor_mensalidade": 40.0,
                                     "valor_dependente": 20.0})
        Plano = cls.env["gz.clinica.plano.comercial"]
        cls.plano_a = Plano.create({
            "name": "Plano A O2C", "convenio_id": cls.conv_a.id, "vigencia_inicio": "2020-01-01",
            "trocas_max": 0, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0,
            "dependentes_max": 5, "taxa_inclusao_dependente": 10.0,
            "prazo_ids": [(0, 0, {"descricao": "Todos", "dias": 90, "aplica_todos": True})]})
        cls.plano_b = Plano.create({
            "name": "Plano B O2C", "convenio_id": cls.conv_b.id, "vigencia_inicio": "2020-01-01",
            "trocas_max": 2, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0,
            "dependentes_max": 5, "taxa_inclusao_dependente": 25.0,
            "prazo_ids": [(0, 0, {"descricao": "Todos", "dias": 90, "aplica_todos": True})]})
        produto = cls.env["product.product"].create({"name": "Consulta O2C", "type": "service"})
        cls.procedimento = cls.env["gz.clinica.procedimento"].create({
            "name": "Consulta O2C", "tipo": "medico", "valor": 100.0,
            "product_id": produto.id})
        cls.recepcao = new_test_user(cls.env, login="o2c_recepcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor = new_test_user(cls.env, login="o2c_gestor",
                                   groups="base.group_user,gz_clinica.group_gestor")
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]

    def setUp(self):
        super().setUp()
        self.mae = self._gz_paciente("Marina Mãe O2C", vat=_cpf("411222333"))
        self.pai = self._gz_paciente("Paulo Pai O2C", vat=_cpf("411222334"))
        self.v_mae = self.Vinculo.create({
            "paciente_id": self.mae.id, "convenio_id": self.conv_a.id,
            "numero_identificacao": "O2C-A", "data_adesao": self.hoje - relativedelta(months=8)})
        self.v_pai = self.Vinculo.create({
            "paciente_id": self.pai.id, "convenio_id": self.conv_b.id,
            "numero_identificacao": "O2C-B", "data_adesao": self.hoje - relativedelta(months=8)})
        self.filha = self._gz_paciente(
            "Laura Filha O2C", vat=_cpf("411222335"),
            data_nascimento=self.hoje - relativedelta(years=24))
        self.v_filha = self.Vinculo.create({
            "paciente_id": self.filha.id, "convenio_id": self.conv_a.id,
            "titular_id": self.mae.id, "tipo_titularidade": "dependente",
            "numero_identificacao": "O2C-A",
            "data_adesao": self.hoje - relativedelta(months=6)})

    def _dependente(self, pessoa, titular_v, **extra):
        return self.Vinculo.create(dict({
            "paciente_id": pessoa.id, "convenio_id": titular_v.convenio_id.id,
            "titular_id": titular_v.paciente_id.id, "tipo_titularidade": "dependente",
            "numero_identificacao": titular_v.numero_identificacao}, **extra))

    def _sem_troca_na_familia_da_mae(self):
        """A família da mãe (trocas_max 0) inclui alguém depois da saída: se a saída tivesse
        gastado troca, a inclusão seria uma substituição e o plano recusaria."""
        novo = self._dependente(self._gz_paciente("Primo O2C", vat=_cpf("411222399")), self.v_mae)
        self.assertTrue(novo.ativo)
        self.assertFalse(novo.evento_ids.filtered("eh_troca"), "não é substituição")


# ═══════════════════════════════════════════════════════════════════════════════
# D10 — um titular só
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_o2c")
class TestO2cTitularUnico(_Pais):

    def test_dependente_da_mae_nao_vira_dependente_do_pai_noutro_convenio(self):
        with self.assertRaises(ValidationError) as recusa:
            self._dependente(self.filha, self.v_pai)
        frase = str(recusa.exception)
        self.assertIn("Marina Mãe O2C", frase, "a recepção lê onde a pessoa já está: o titular")
        self.assertIn("Convênio A O2C", frase, "e o convênio")
        self.assertIn("Mudar de titular", frase, "e o caminho para trocar")

    def test_religar_noutra_familia_tambem_recusa(self):
        """Nem pela reativação: a filha nunca fica ativa em duas famílias."""
        desligado = self._dependente(self.filha, self.v_pai, ativo=False)
        with self.assertRaises(ValidationError):
            desligado.write({"ativo": True})
        ativos = self.Vinculo.sudo().search([
            ("paciente_id", "=", self.filha.id), ("ativo", "=", True),
            ("tipo_titularidade", "=", "dependente")])
        self.assertEqual(ativos.titular_id, self.mae, "um titular só")

    def test_rpc_da_recepcao_tambem_recusa(self):
        with self.assertRaises(ValidationError):
            self.Vinculo.with_user(self.recepcao).create({
                "paciente_id": self.filha.id, "convenio_id": self.conv_b.id,
                "titular_id": self.pai.id, "tipo_titularidade": "dependente",
                "numero_identificacao": "O2C-B"})

    def test_mesmo_titular_em_dois_convenios_continua_valendo(self):
        v_mae_b = self.Vinculo.create({"paciente_id": self.mae.id, "convenio_id": self.conv_b.id,
                                       "numero_identificacao": "O2C-B2"})
        segundo = self._dependente(self.filha, v_mae_b)
        self.assertTrue(segundo.ativo, "a mesma família em dois convênios é um titular só")

    def test_dependente_numa_e_titular_noutra_vale_como_no_20(self):
        """A regra exata do 20: só "dependente de dois titulares" é barrado. A pessoa dependente
        na A pode ser TITULAR do próprio contrato noutro convênio."""
        proprio = self.Vinculo.create({"paciente_id": self.filha.id,
                                       "convenio_id": self.conv_b.id,
                                       "numero_identificacao": "O2C-PROPRIO"})
        self.assertTrue(proprio.ativo and self.v_filha.ativo)


# ═══════════════════════════════════════════════════════════════════════════════
# P2 / S8 — Mudar de titular
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_o2c")
class TestO2cMudarTitular(_Pais):

    def test_mudar_de_titular_num_passo_com_registro(self):
        antigo = self.v_filha.with_user(self.recepcao)
        novo = antigo.gz_mudar_titular(self.v_pai, motivo="A filha escolheu.")
        self.assertFalse(self.v_filha.ativo, "o vínculo antigo encerra")
        self.assertTrue(novo.ativo)
        self.assertEqual((novo.titular_id, novo.convenio_id, novo.tipo_titularidade),
                         (self.pai, self.conv_b, "dependente"))
        self.assertEqual(novo.numero_identificacao, "O2C-B", "a UC é a do novo titular")
        self.assertEqual(novo.plano_id, self.plano_b, "o plano da família nova")
        self.assertEqual(self.filha.gz_titular_familia_id, self.pai)
        saida = self.v_filha.sudo().evento_ids.filtered(lambda e: e.tipo == "exclusao")
        self.assertEqual(len(saida), 1, "a saída da família antiga fica no histórico")
        self.assertTrue(saida.gz_sem_troca, "e não gasta troca da família antiga")
        self.assertEqual(saida.titular_id, self.mae)
        self.assertIn("Paulo Pai O2C", saida.motivo)
        self.assertIn("A filha escolheu.", saida.motivo)
        entrada = novo.sudo().evento_ids.filtered(lambda e: e.tipo == "inclusao")
        self.assertEqual(len(entrada), 1, "a entrada na nova família também")
        self.assertEqual(entrada.valor, 25.0, "com a taxa de inclusão do plano de lá")
        for pessoa in (self.filha, self.mae, self.pai):
            notas = pessoa.sudo().message_ids.mapped("body")
            self.assertTrue(any("Mudou de titular" in str(n) and self.recepcao.name in str(n)
                                for n in notas), "registro na ficha de %s" % pessoa.name)

    def test_prazo_de_uso_ja_cumprido_segue_na_familia_nova(self):
        """Decisão do coordenador (24/11): mudar de família não recomeça o prazo de uso do
        desconto — a filha, na família da mãe há 6 meses, entra na do pai com o prazo cumprido."""
        novo = self.v_filha.with_user(self.recepcao).gz_mudar_titular(self.v_pai)
        inicio = self.hoje - relativedelta(months=6)
        self.assertEqual(novo.gz_prazo_desde, inicio)
        self.assertEqual(novo.gz_desconto_liberado_em(self.procedimento),
                         inicio + timedelta(days=90), "o prazo não recomeça")
        # se sair e VOLTAR a este vínculo, é reinclusão: recomeça da volta (regra de sempre)
        novo.write({"ativo": False})
        novo.write({"ativo": True})
        self.assertFalse(novo.gz_prazo_desde)

    def test_saida_nao_gasta_troca_da_familia_antiga(self):
        self.v_filha.with_user(self.recepcao).gz_mudar_titular(self.v_pai)
        self._sem_troca_na_familia_da_mae()

    def test_legado_em_duas_familias_sai_das_duas(self):
        """O caso antigo de dois titulares: depois do ato, a pessoa é dependente de um só."""
        v_mae_b = self.Vinculo.create({"paciente_id": self.mae.id, "convenio_id": self.conv_b.id,
                                       "numero_identificacao": "O2C-B3"})
        no_b = self._dependente(self.filha, v_mae_b)
        terceiro = self._gz_paciente("Tio Titular O2C", vat=_cpf("411222336"))
        v_tio = self.Vinculo.create({"paciente_id": terceiro.id, "convenio_id": self.conv_a.id,
                                     "numero_identificacao": "O2C-A2"})
        self.Vinculo.with_user(self.recepcao).browse(self.v_filha.id).gz_mudar_titular(v_tio)
        self.assertFalse(self.v_filha.ativo or no_b.ativo, "os dois vínculos com a mãe encerram")
        self.assertEqual(self.filha.gz_titular_familia_id, terceiro)

    def test_recusa_o_que_nao_e_dependente_nem_titular(self):
        with self.assertRaisesRegex(UserError, "dependente"):
            self.v_mae.gz_mudar_titular(self.v_pai)
        with self.assertRaisesRegex(UserError, "contrato ativo do novo titular"):
            self.v_filha.gz_mudar_titular(self.v_filha)
        with self.assertRaisesRegex(UserError, "já é dependente"):
            self.v_filha.gz_mudar_titular(self.v_mae)

    def test_so_recepcao_ou_gestor(self):
        medico = new_test_user(self.env, login="o2c_sem_papel", groups="base.group_user")
        with self.assertRaises(AccessError):
            self.v_filha.with_user(medico).gz_mudar_titular(self.v_pai)
        self.assertTrue(self.v_filha.ativo)

    def test_familia_nova_que_recusa_nao_muda_nada(self):
        """O limite do plano de lá recusa: a pessoa continua onde estava (um ato só)."""
        plano =self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano B1 O2C", "convenio_id": self.conv_b.id,
            "vigencia_inicio": "2020-01-01", "dependentes_max": 1, "trocas_max": 1,
            "trocas_periodo_meses": 12})
        v_tia = self.Vinculo.create({
            "paciente_id": self._gz_paciente("Tia O2C", vat=_cpf("411222338")).id,
            "convenio_id": self.conv_b.id, "numero_identificacao": "O2C-B4",
            "plano_id": plano.id})
        self._dependente(self._gz_paciente("Sobrinho O2C", vat=_cpf("411222340")), v_tia)
        with self.assertRaisesRegex(UserError, "permite até 1"):
            with self.env.cr.savepoint():
                self.v_filha.gz_mudar_titular(v_tia)
        self.v_filha.invalidate_recordset()
        self.assertTrue(self.v_filha.ativo, "nada mudou")
        self.assertEqual(self.filha.gz_titular_familia_id, self.mae)

    def test_s8_janela_diz_o_que_vai_acontecer_e_sim_executa(self):
        acao = self.v_filha.with_user(self.recepcao).action_gz_mudar_titular()
        Assistente = self.env["gz.clinica.vinculo.mudar.titular.wizard"].with_user(self.recepcao)
        form = Form(Assistente.with_context(**acao["context"]))
        form.novo_id = self.v_pai
        texto = form.previa_texto or ""
        self.assertIn("Laura Filha O2C sai da família de Marina Mãe O2C", texto)
        self.assertIn("(sem gastar substituição)", texto)
        self.assertIn("entra na de Paulo Pai O2C", texto)
        self.assertIn("taxa de inclusão R$ 25,00", texto)
        self.assertFalse(form.previa_erro)
        self.assertTrue(self.v_filha.ativo, "a janela aberta não grava nada (\"Não\" só fecha)")
        form.save().action_sim()
        self.assertFalse(self.v_filha.ativo)
        self.assertEqual(self.filha.gz_titular_familia_id, self.pai)

    def test_s8_janela_mostra_a_recusa_antes(self):
        plano = self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano Cheio O2C", "convenio_id": self.conv_b.id,
            "vigencia_inicio": "2020-01-01", "dependentes_max": 1, "trocas_max": 1,
            "trocas_periodo_meses": 12})
        v_tia = self.Vinculo.create({
            "paciente_id": self._gz_paciente("Tia Cheia O2C", vat=_cpf("411222341")).id,
            "convenio_id": self.conv_b.id, "numero_identificacao": "O2C-B5",
            "plano_id": plano.id})
        self._dependente(self._gz_paciente("Sobrinha O2C", vat=_cpf("411222342")), v_tia)
        previa = self.v_filha.gz_mudar_titular_previa(v_tia)
        self.assertIn("permite até 1", previa["erro"])
        self.assertFalse(previa["texto"])


# ═══════════════════════════════════════════════════════════════════════════════
# D10 — o legado (migração 19.0.85.7.0)
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_o2c")
class TestO2cLegado(_Pais):

    def _duas_familias(self):
        """O dado de antes da regra: a filha ativa como dependente da mãe E do pai (gravado
        direto no banco, como estava em produção antes da 19.0.85.7.0)."""
        no_pai = self._dependente(self.filha, self.v_pai, ativo=False)
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET ativo = true WHERE id = %s",
                            (no_pai.id,))
        self.Vinculo.invalidate_model()
        return no_pai

    def test_migracao_marca_lista_e_avisa_sem_escolher(self):
        no_pai = self._duas_familias()
        _migracao("end-o2c_titular.py").migrate(self.env.cr, "19.0.85.6.0")
        self.assertTrue(self.v_filha.gz_titular_unico_legado and no_pai.gz_titular_unico_legado,
                        "as duas, sem escolher nenhuma")
        self.assertFalse(self.v_mae.gz_titular_unico_legado)
        acao = self.env.ref("gz_clinica.action_gz_titular_unico_legado")
        lista = self.Vinculo.search(ast.literal_eval(acao.domain))
        self.assertIn(self.v_filha, lista)
        self.assertIn(no_pai, lista)
        atividades = self.env["mail.activity"].search([
            ("res_model", "=", "res.partner"), ("res_id", "=", self.filha.id),
            ("summary", "=", "Dependente de mais de um titular: resolver")])
        # obra 2811 (F2.1/F2.2): uma tarefa do gestor para cada responsável das unidades das
        # famílias (a regra única), e não mais uma só ao administrador
        responsaveis = self.env["res.users"]
        for unidade in (self.v_filha | no_pai).convenio_id.convenio_company_id \
                or self.env.company:
            responsaveis |= unidade._gz_contato_responsaveis()
        self.assertEqual(atividades.user_id, responsaveis)
        self.assertEqual(len(atividades), len(responsaveis))
        self.assertEqual(atividades.activity_type_id,
                         self.env.ref("gz_clinica.mail_activity_type_gestao_contratos"))
        for uma in atividades:
            self.assertIn("Marina Mãe O2C", str(uma.note))
        _migracao("end-o2c_titular.py").migrate(self.env.cr, "19.0.85.6.0")
        self.assertEqual(len(atividades.search([
            ("res_model", "=", "res.partner"), ("res_id", "=", self.filha.id),
            ("summary", "=", "Dependente de mais de um titular: resolver")])), len(responsaveis),
            "idempotente: não duplica")
        _migracao("end-o2c_titular.py").migrate(self.env.cr, None)    # instalação nova: nada

    def test_legado_continua_editavel_e_sai_sozinho(self):
        no_pai = self._duas_familias()
        _migracao("end-o2c_titular.py").migrate(self.env.cr, "19.0.85.6.0")
        # gravar no legado não estoura a regra entre eles (a atualização não quebra o dia a dia)
        self.v_filha.write({"titular_id": self.mae.id})
        # uma TERCEIRA família continua recusada
        tio = self._gz_paciente("Tio O2C", vat=_cpf("411222343"))
        v_tio = self.Vinculo.create({"paciente_id": tio.id, "convenio_id": self.conv_b.id,
                                     "numero_identificacao": "O2C-B6"})
        conv_c = self.env["res.partner"].create({
            "name": "Convênio C O2C", "is_company": True, "is_convenio": True})
        v_tio_c = self.Vinculo.create({"paciente_id": tio.id, "convenio_id": conv_c.id,
                                       "numero_identificacao": "O2C-C"})
        with self.assertRaises(ValidationError):
            self._dependente(self.filha, v_tio_c)
        self.assertTrue(v_tio.ativo)
        # o gestor tira a filha da família do pai: a marca sai das duas linhas
        no_pai.write({"ativo": False})
        self.assertFalse(self.v_filha.gz_titular_unico_legado or no_pai.gz_titular_unico_legado)

    def test_marca_do_legado_e_so_do_sistema(self):
        with self.assertRaisesRegex(UserError, "só do sistema"):
            self.v_filha.with_user(self.gestor).with_context(
                gz_titular_unico_legado=True).write({"gz_titular_unico_legado": True})


# ═══════════════════════════════════════════════════════════════════════════════
# D4 — o dependente que vira titular
# ═══════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_o2c")
class TestO2cViraTitular(_Pais):

    def test_d4a_configuracao_nasce_desligada_nas_cinco(self):
        self.assertFalse(any(self.env["res.company"].search([]).mapped(
            "gz_saida_dependente_pelo_proprio")))

    def test_d4b_saida_para_ter_o_proprio_contrato_nao_gasta_troca(self):
        self.v_filha.with_user(self.recepcao).gz_sair_para_ser_titular()
        self.assertFalse(self.v_filha.ativo)
        saida = self.v_filha.sudo().evento_ids.filtered(lambda e: e.tipo == "exclusao")
        self.assertTrue(saida.gz_sem_troca)
        self.assertIn("próprio contrato", saida.motivo)
        self._sem_troca_na_familia_da_mae()

    def test_d4c_contrato_novo_ate_30_dias_herda_o_prazo(self):
        self.v_filha.with_user(self.recepcao).gz_sair_para_ser_titular()
        proprio = self.Vinculo.create({"paciente_id": self.filha.id,
                                       "convenio_id": self.conv_a.id,
                                       "numero_identificacao": "O2C-FILHA"})
        inicio = self.hoje - relativedelta(months=6)
        self.assertEqual(proprio.gz_prazo_desde, inicio, "o prazo não recomeça")
        self.assertEqual(proprio.gz_desconto_liberado_em(self.procedimento),
                         inicio + timedelta(days=90))

    def test_d4c_contrato_novo_depois_de_30_dias_recomeca(self):
        with freeze_time(fields.Datetime.now() - timedelta(days=40)):
            self.v_filha.with_user(self.recepcao).gz_sair_para_ser_titular()
        proprio = self.Vinculo.create({"paciente_id": self.filha.id,
                                       "convenio_id": self.conv_a.id,
                                       "numero_identificacao": "O2C-FILHA2"})
        self.assertFalse(proprio.gz_prazo_desde)
        self.assertEqual(proprio.gz_desconto_liberado_em(self.procedimento),
                         proprio.data_adesao + timedelta(days=90), "recomeça da adesão")

    def test_d4c_aprovacao_do_contrato_novo_tambem_herda(self):
        """O "Contrato novo" do site/balcão nasce desligado (aguardando) e a aprovação liga."""
        self.v_filha.with_user(self.recepcao).gz_sair_para_ser_titular()
        pedido = self.Vinculo.sudo().create({
            "paciente_id": self.filha.id, "convenio_id": self.conv_a.id,
            "numero_identificacao": "O2C-FILHA3", "ativo": False, "aguardando_aprovacao": True})
        pedido.write({"ativo": True})    # a aprovação (caminho do servidor, `sudo`)
        self.assertEqual(pedido.gz_prazo_desde, self.hoje - relativedelta(months=6))

    def test_d4a_desligada_recepcao_conclui_como_hoje(self):
        self.assertFalse(self.env.company.gz_saida_dependente_pelo_proprio)
        self.v_filha.with_user(self.recepcao).gz_sair_para_ser_titular()
        self.assertFalse(self.v_filha.ativo)

    def test_d4a_ligada_gestor_conclui_adulto_com_uc_e_titular_avisado(self):
        self.env["res.company"].search([]).write({"gz_saida_dependente_pelo_proprio": True})
        with self.assertRaises(AccessError):
            self.v_filha.with_user(self.recepcao).gz_sair_para_ser_titular()
        with self.assertRaisesRegex(UserError, "UC no nome"):
            self.v_filha.with_user(self.gestor).gz_sair_para_ser_titular()
        self.Vinculo.sudo().create({
            "paciente_id": self.filha.id, "convenio_id": self.conv_a.id,
            "numero_identificacao": "O2C-FILHA4", "ativo": False, "aguardando_aprovacao": True})
        self.v_filha.with_user(self.gestor).gz_sair_para_ser_titular()
        self.assertFalse(self.v_filha.ativo)
        avisos = self.mae.sudo().message_ids.filtered(lambda m: self.mae in m.partner_ids)
        self.assertTrue(any("saiu da sua família" in str(m.body) for m in avisos),
                        "o titular é avisado (sem veto)")

    def test_d4a_ligada_menor_nao_assina_a_propria_saida(self):
        self.env["res.company"].search([]).write({"gz_saida_dependente_pelo_proprio": True})
        menino = self._gz_paciente("Menino O2C", vat=_cpf("411222344"),
                                   data_nascimento=self.hoje - relativedelta(years=10))
        v_menino = self._dependente(menino, self.v_mae)
        with self.assertRaisesRegex(UserError, "adulto"):
            v_menino.with_user(self.gestor).gz_sair_para_ser_titular()
        self.assertTrue(v_menino.ativo)
