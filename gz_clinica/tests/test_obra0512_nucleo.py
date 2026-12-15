# -*- coding: utf-8 -*-
"""Obra 0512, frente NÚCLEO (gz_clinica 19.0.85.9.0) — família e contrato.

* N1 · Q47: titular só ADULTO (18 anos na data da UNIDADE, com a data de nascimento), em todo
  caminho que faz alguém PASSAR a titular ativo ou aguardando (create/write do vínculo e a
  transferência). O óbito sem dependente adulto aponta "Cancelar por falecimento (sem multa)".
  O titular que já existe e não muda fica como está; a válvula de sistema (`gz_transferencia`, a
  sentinela, em `sudo`) continua valendo; a do cliente, não. Falha no main 87edc77: não havia a
  regra (`_gz_exigir_titular_adulto` não existia e o menor virava titular por qualquer caminho).
* N2 · a idade máxima do dependente saiu (rotina, aviso CLI-8, campos do plano). Falha no main:
  os campos, os métodos e a rotina existiam.
* N4 · Q49: `gz_sair_pelo_proprio` — o dependente adulto assina a própria saída (recepção, sem
  gestor, sem UC no nome dele, sem gastar troca, titular avisado). Falha no main: o método não
  existia.
* N5 · Q50: a prévia do "Incluir de novo" aponta PRIMEIRO o "Desfazer a saída" do gestor quando ele
  é possível. Falha no main: a prévia não falava dele.
* N6 · guarda da regra do dependente: família cancelada → um ex-dependente adulto vira titular de
  UC própria e outro entra como dependente de outro titular, sem recusa (passa também no main, de
  propósito: é a guarda de que a Q47 não fecha esses caminhos).

N3 (Q51, a remessa só aponta) está em `test_o1c_remessa.py`, seção 2; a chave D4a removida, no
guarda de `test_s_d1_obra2811.py`.

Rodar: --test-tags gz_0512_nucleo
"""
import importlib.util
from datetime import date, datetime
from pathlib import Path

from dateutil.relativedelta import relativedelta

from odoo.exceptions import AccessError, UserError
from odoo.tests import freeze_time, new_test_user, tagged

from odoo.addons.gz_base.hoje import hoje as hoje_da_unidade

from .comum import GzClinicaTestCase, docs_da_transferencia, marca_do_servidor

MODULO = Path(__file__).resolve().parent.parent
FRASE_OBITO = "Cancelar por falecimento (sem multa)"


def _migracao(nome):
    [caminho] = sorted(MODULO.glob("migrations/19.0.85.9.0/%s" % nome))
    spec = importlib.util.spec_from_file_location(
        "gz_mig_0512_" + caminho.stem.replace("-", "_"), caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


class _Base0512(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": False})
        # Correção 1 (REV-8): o "hoje" do teste é o da UNIDADE (`gz_base.hoje`), o mesmo da regra
        # (`_gz_exigir_titular_adulto`). Com a data do usuário, entre 21h e 24h de Brasília a
        # borda "fez 18 hoje / faz 18 amanhã" caía num dia diferente do da regra.
        cls.hoje = hoje_da_unidade(cls.env, cls.env.company)
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa 0512", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 30.0, "valor_dependente": 15.0})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família 0512", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 0, "trocas_periodo_meses": 12,
            "quarentena_reinclusao_dias": 0, "dependentes_max": 6})
        cls.recepcao = new_test_user(cls.env, login="n0512_recepcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor = new_test_user(cls.env, login="n0512_gestor",
                                   groups="base.group_user,gz_clinica.group_gestor")
        cls.n = 0

    def _anos(self, anos, dias=0):
        return self.hoje - relativedelta(years=anos) + relativedelta(days=dias)

    def _uc(self):
        type(self).n += 1
        return "UC-0512-%03d" % self.n

    def _titular(self, nome="Titular 0512", **extra):
        pessoa = self._gz_paciente(nome)
        return self.Vinculo.create(dict({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "numero_identificacao": self._uc()}, **extra))

    def _dep(self, v_tit, nome, nascimento=None):
        extra = {} if nascimento is None else {"data_nascimento": nascimento}
        pessoa = self._gz_paciente(nome, **extra)
        return self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": v_tit.paciente_id.id,
            "numero_identificacao": v_tit.numero_identificacao})


# ═════════════════════════════════════════════════════════════════════════════════════════
# N1 · Q47 — titular só adulto
# ═════════════════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_0512_nucleo")
class TestN1TitularAdulto(_Base0512):

    # ── a regra, num ponto só ────────────────────────────────────────────────────────────
    def test_regra_sem_nascimento_menor_e_adulto(self):
        exigir = self.Vinculo._gz_exigir_titular_adulto
        empresa = self.env.company
        with self.assertRaisesRegex(UserError, "sem a data de nascimento"):
            exigir(self._gz_paciente("Sem nascimento", data_nascimento=False), empresa)
        with self.assertRaisesRegex(UserError, "tem 17 anos"):
            exigir(self._gz_paciente("Faz 18 amanhã", data_nascimento=self._anos(18, 1)), empresa)
        self.assertIsNone(exigir(self._gz_paciente("Fez 18 hoje",
                                                   data_nascimento=self._anos(18)), empresa))

    def test_conta_na_data_da_unidade_nao_na_do_servidor(self):
        """01h30 UTC de 15/06 é 22h30 de 14/06 em Brasília: quem nasceu em 15/06/2008 ainda tem 17
        anos na unidade (o dia UTC já diria 18)."""
        empresa = self.env["res.company"].create({"name": "Unidade 0512 (fuso)"})
        empresa.partner_id.tz = "America/Sao_Paulo"
        pessoa = self._gz_paciente("Aniversariante 0512", data_nascimento=date(2008, 6, 15))
        with freeze_time(datetime(2026, 6, 15, 1, 30)):
            with self.assertRaisesRegex(UserError, "tem 17 anos"):
                self.Vinculo._gz_exigir_titular_adulto(pessoa, empresa)
        with freeze_time(datetime(2026, 6, 15, 12, 0)):
            self.Vinculo._gz_exigir_titular_adulto(pessoa, empresa)

    # ── create / write do vínculo ────────────────────────────────────────────────────────
    def test_contrato_novo_de_menor_ou_sem_nascimento_e_recusado(self):
        for nome, nascimento, texto in (("Menor 0512", self._anos(16), "tem 16 anos"),
                                        ("Sem data 0512", False, "sem a data de nascimento")):
            pessoa = self._gz_paciente(nome, data_nascimento=nascimento)
            with self.subTest(nome=nome), self.assertRaisesRegex(UserError, texto):
                self.Vinculo.with_user(self.recepcao).create({
                    "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
                    "numero_identificacao": self._uc()})
            with self.subTest(nome=nome, aguardando=True), \
                    self.assertRaisesRegex(UserError, texto):
                self.Vinculo.with_user(self.recepcao).sudo().create({
                    "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
                    "numero_identificacao": self._uc(), "ativo": False,
                    "aguardando_aprovacao": True})

    def test_contrato_novo_de_adulto_passa_e_dependente_menor_continua_livre(self):
        v_tit = self._titular("Adulta 0512")
        self.assertTrue(v_tit.ativo)
        bebe = self._dep(v_tit, "Bebê 0512", nascimento=self._anos(1))
        self.assertTrue(bebe.ativo, "dependente é qualquer um, de qualquer idade")

    def test_religar_ou_aprovar_titular_menor_e_recusado(self):
        menor = self._gz_paciente("Menor religado 0512", data_nascimento=self._anos(17))
        sistema = self.Vinculo.sudo().with_context(gz_transferencia=marca_do_servidor())
        # o registro volta ao ambiente do teste: o do caminho de sistema leva a marca junto
        desligado = self.Vinculo.browse(sistema.create({
            "paciente_id": menor.id, "convenio_id": self.convenio.id,
            "numero_identificacao": self._uc(), "ativo": False}).id)
        with self.assertRaisesRegex(UserError, "tem 17 anos"):
            desligado.with_user(self.recepcao).write({"ativo": True})
        aguardando = self.Vinculo.browse(sistema.create({
            "paciente_id": menor.id, "convenio_id": self.convenio.id,
            "numero_identificacao": self._uc(), "ativo": False,
            "aguardando_aprovacao": True}).id)
        with self.assertRaisesRegex(UserError, "tem 17 anos"):
            aguardando.sudo().write({"ativo": True, "aguardando_aprovacao": False})
        self.assertFalse(desligado.ativo)
        self.assertFalse(aguardando.ativo)

    def test_aprovacao_do_adulto_continua_passando(self):
        """O pré-cadastro do site/balcão nasce aguardando pela válvula de sistema e a aprovação o
        liga (a mesma gravação do `gz_clinica_adesao`, `_gz_ativar_titular`)."""
        adulto = self._gz_paciente("Adulto aprovado 0512", data_nascimento=self._anos(30))
        pedido = self.Vinculo.browse(self.Vinculo.sudo().with_context(
            gz_transferencia=marca_do_servidor()).create({
                "paciente_id": adulto.id, "convenio_id": self.convenio.id,
                "numero_identificacao": self._uc(), "ativo": False,
                "aguardando_aprovacao": True}).id)
        pedido.sudo().write({"ativo": True, "aguardando_aprovacao": False})
        self.assertTrue(pedido.ativo)

    def test_trocar_a_pessoa_do_titular_para_um_menor_e_recusado(self):
        menor = self._gz_paciente("Menor troca 0512", data_nascimento=self._anos(12))
        pendente = self.Vinculo.browse(self.Vinculo.sudo().with_context(
            gz_transferencia=marca_do_servidor()).create({
                "paciente_id": self._gz_paciente("Adulto troca 0512").id,
                "convenio_id": self.convenio.id, "numero_identificacao": self._uc(),
                "ativo": False, "aguardando_aprovacao": True}).id)
        with self.assertRaisesRegex(UserError, "tem 12 anos"):
            pendente.sudo().write({"paciente_id": menor.id})

    def test_titular_que_ja_existe_e_nao_muda_fica_como_esta(self):
        """O legado (o titular menor gravado antes da regra) não é recusado ao editar outro dado."""
        menor = self._gz_paciente("Legado menor 0512", data_nascimento=self._anos(15))
        legado = self.Vinculo.sudo().with_context(gz_transferencia=marca_do_servidor()).create({
            "paciente_id": menor.id, "convenio_id": self.convenio.id,
            "numero_identificacao": self._uc()})
        legado = self.Vinculo.browse(legado.id)
        legado.write({"data_validade": self.hoje + relativedelta(years=1)})
        self.assertTrue(legado.ativo)

    def test_valvula_do_cliente_nao_vale(self):
        """`gz_transferencia=True` vindo do cliente (mesmo com o botão em `sudo`) não desliga a
        regra: só a sentinela do servidor."""
        menor = self._gz_paciente("Menor forja 0512", data_nascimento=self._anos(16))
        with self.assertRaisesRegex(UserError, "tem 16 anos"):
            self.Vinculo.sudo().with_context(gz_transferencia=True).create({
                "paciente_id": menor.id, "convenio_id": self.convenio.id,
                "numero_identificacao": self._uc()})

    # ── transferência ────────────────────────────────────────────────────────────────────
    def test_transferencia_para_menor_e_recusada(self):
        v_tit = self._titular("Titular separação 0512")
        filho = self._dep(v_tit, "Filho menor 0512", nascimento=self._anos(15))
        with self.assertRaisesRegex(UserError, "tem 15 anos") as erro:
            v_tit.gz_transferir_titularidade(filho, "sai", "Separação",
                                             **docs_da_transferencia("separacao"))
        self.assertNotIn(FRASE_OBITO, str(erro.exception), "só no óbito")
        self.assertTrue(v_tit.ativo)
        self.assertEqual(filho.tipo_titularidade, "dependente")

    def test_transferencia_para_dependente_sem_nascimento_e_recusada(self):
        v_tit = self._titular("Titular sem data 0512")
        esposa = self._dep(v_tit, "Esposa sem data 0512", nascimento=False)
        with self.assertRaisesRegex(UserError, "sem a data de nascimento"):
            v_tit.gz_transferir_titularidade(esposa, "sai", "Falecimento",
                                             **docs_da_transferencia())

    def test_obito_so_com_filhos_menores_aponta_cancelar_por_falecimento(self):
        v_tit = self._titular("Titular óbito 0512")
        filho = self._dep(v_tit, "Filho óbito 0512", nascimento=self._anos(10))
        self._dep(v_tit, "Filha óbito 0512", nascimento=self._anos(8))
        with self.assertRaises(UserError) as erro:
            v_tit.gz_transferir_titularidade(filho, "sai", "Falecimento",
                                             **docs_da_transferencia())
        self.assertIn("tem 10 anos", str(erro.exception))
        self.assertIn(FRASE_OBITO, str(erro.exception))
        self.assertTrue(v_tit.ativo)

    def test_obito_com_outro_dependente_adulto_nao_aponta_o_cancelamento(self):
        v_tit = self._titular("Titular óbito b 0512")
        filho = self._dep(v_tit, "Filho óbito b 0512", nascimento=self._anos(10))
        self._dep(v_tit, "Esposa óbito b 0512", nascimento=self._anos(40))
        with self.assertRaises(UserError) as erro:
            v_tit.gz_transferir_titularidade(filho, "sai", "Falecimento",
                                             **docs_da_transferencia())
        self.assertNotIn(FRASE_OBITO, str(erro.exception))

    def test_preparo_da_recepcao_tambem_recusa(self):
        """A recepção prepara ("Enviar ao gestor") pela MESMA conferência."""
        v_tit = self._titular("Titular preparo 0512")
        filho = self._dep(v_tit, "Filho preparo 0512", nascimento=self._anos(14))
        docs = docs_da_transferencia()
        with self.assertRaisesRegex(UserError, "tem 14 anos"):
            self.env["gz.clinica.transferencia"].with_user(self.recepcao)._gz_preparar(
                v_tit, filho, "sai", "obito", "Falecimento", docs["prova"], "prova.pdf",
                docs["termo_novo"], "termo.pdf")

    def test_transferencia_para_adulto_continua(self):
        v_tit = self._titular("Titular ok 0512")
        esposa = self._dep(v_tit, "Esposa ok 0512", nascimento=self._anos(35))
        v_tit.gz_transferir_titularidade(esposa, "sai", "Falecimento", **docs_da_transferencia())
        self.assertEqual(esposa.tipo_titularidade, "titular")
        self.assertTrue(esposa.ativo)


# ═════════════════════════════════════════════════════════════════════════════════════════
# N2 — a idade máxima do dependente saiu
# ═════════════════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_0512_nucleo")
class TestN2IdadeMaximaSaiu(_Base0512):

    def test_campos_metodos_rotina_e_aviso_sairam(self):
        Plano = self.env["gz.clinica.plano.comercial"]
        for campo in ("idade_max_dependente", "acao_idade"):
            self.assertNotIn(campo, Plano._fields, campo)
        for metodo in ("_cron_gz_idade_dependentes", "_gz_aplicar_idade", "_gz_idade_vale_para",
                       "_gz_aviso_idade_dependente"):
            self.assertFalse(hasattr(self.Vinculo, metodo), metodo)
        self.assertFalse(self.env.ref("gz_clinica.cron_gz_idade_dependentes",
                                      raise_if_not_found=False))
        arco = Plano.get_views([(False, "form")])["views"]["form"]["arch"]
        self.assertNotIn("idade_max", arco)

    def test_historico_e_gancho_do_parentesco_ficam(self):
        """Os tipos de evento ficam (histórico; o relatório do balcão ainda os lê) e o gancho
        `_gz_parentesco` também (o balcão o sobrescreve e o mostra nos fluxos)."""
        tipos = dict(self.Evento._fields["tipo"].selection)
        self.assertIn("aviso_idade", tipos)
        self.assertIn("saida_idade", tipos)
        self.assertTrue(hasattr(self.Vinculo, "_gz_parentesco"))

    def test_dependente_de_qualquer_idade_entra_e_fica(self):
        v_tit = self._titular("Titular idade 0512")
        avo = self._dep(v_tit, "Avó 0512", nascimento=self._anos(80))
        self.assertTrue(avo.ativo)
        self.assertFalse(avo.evento_ids.filtered(lambda e: e.tipo in ("aviso_idade",
                                                                       "saida_idade")))

    def test_migracao_remove_a_rotina_e_e_idempotente(self):
        modulo = _migracao("post-idade_e_d4a.py")
        modelo = self.env["ir.model"]._get("gz.clinica.paciente.convenio")
        cron = self.env["ir.cron"].create({
            "name": "GZ Convênio: idade máxima (teste 0512)", "model_id": modelo.id,
            "state": "code", "code": "model.browse()", "interval_number": 1,
            "interval_type": "days"})
        self.env["ir.model.data"].create({
            "module": "gz_clinica", "name": "cron_gz_idade_dependentes", "model": "ir.cron",
            "res_id": cron.id})
        acao = cron.ir_actions_server_id
        self.assertTrue(modulo.remover_rotina(self.env))
        self.assertFalse(cron.exists())
        self.assertFalse(acao.exists())
        self.assertFalse(modulo.remover_rotina(self.env), "idempotente")
        modulo.registrar_o_que_havia(self.env.cr)     # só loga; não levanta sem as colunas

    def test_migracao_pre_remove_as_telas_orfas(self):
        modulo = _migracao("pre-telas_orfas.py")
        for nome in modulo.TELAS:
            self.assertFalse(self.env.ref("gz_clinica." + nome, raise_if_not_found=False), nome)
        tela = self.env["ir.ui.view"].create({
            "name": "tela órfã 0512", "type": "qweb", "arch": "<t t-name='x'><div/></t>"})
        self.env["ir.model.data"].create({
            "module": "gz_clinica", "name": modulo.TELAS[1], "model": "ir.ui.view",
            "res_id": tela.id})
        self.env.flush_all()
        self.assertEqual(modulo.apagar_telas(self.env.cr), [modulo.TELAS[1]])
        self.assertEqual(modulo.apagar_telas(self.env.cr), [], "idempotente")
        self.env.invalidate_all()
        self.assertFalse(tela.exists())


# ═════════════════════════════════════════════════════════════════════════════════════════
# N4 · Q49 — o dependente adulto assina a própria saída
# ═════════════════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_0512_nucleo")
class TestN4SairPeloProprio(_Base0512):

    def setUp(self):
        super().setUp()
        self.v_tit = self._titular("Mãe Q49 0512")
        self.mae = self.v_tit.paciente_id
        self.v_filha = self._dep(self.v_tit, "Filha adulta Q49 0512", nascimento=self._anos(22))

    def test_recepcao_conclui_sem_gestor_sem_uc_e_sem_gastar_troca(self):
        self.v_filha.with_user(self.recepcao).gz_sair_pelo_proprio("Vai morar fora")
        self.assertFalse(self.v_filha.ativo)
        saida = self.v_filha.sudo().evento_ids.filtered(lambda e: e.tipo == "exclusao")
        self.assertEqual(len(saida), 1)
        self.assertTrue(saida.gz_sem_troca, "a família não escolheu: não gasta troca")
        self.assertIn("a pedido próprio", saida.motivo)
        self.assertIn("Vai morar fora", saida.motivo)
        # o plano não permite troca nenhuma: a próxima entrada é A MAIS, não substituição
        novo = self._dep(self.v_tit, "Sobrinho Q49 0512")
        self.assertFalse(novo.evento_ids.filtered(lambda e: e.tipo == "inclusao").eh_troca)

    def test_o_titular_e_avisado_sem_veto(self):
        self.v_filha.with_user(self.recepcao).gz_sair_pelo_proprio()
        avisos = self.mae.sudo().message_ids.filtered(lambda m: self.mae in m.partner_ids)
        self.assertTrue(any("a pedido próprio" in str(m.body) for m in avisos))
        self.assertTrue(self.v_tit.ativo, "o contrato do titular continua")

    def test_menor_ou_sem_nascimento_nao_assina_a_propria_saida(self):
        menino = self._dep(self.v_tit, "Menino Q49 0512", nascimento=self._anos(12))
        with self.assertRaisesRegex(UserError, "assinar a própria saída"):
            menino.with_user(self.recepcao).gz_sair_pelo_proprio()
        sem_data = self._dep(self.v_tit, "Sem data Q49 0512", nascimento=False)
        with self.assertRaisesRegex(UserError, "sem a data de nascimento"):
            sem_data.with_user(self.recepcao).gz_sair_pelo_proprio()
        self.assertTrue(menino.ativo and sem_data.ativo)

    def test_so_o_dependente_ativo_e_so_recepcao_ou_administrador(self):
        with self.assertRaisesRegex(UserError, "dependente"):
            self.v_tit.with_user(self.recepcao).gz_sair_pelo_proprio()
        sem_papel = new_test_user(self.env, login="n0512_sem_papel", groups="base.group_user")
        with self.assertRaises(AccessError):
            self.v_filha.with_user(sem_papel).gz_sair_pelo_proprio()
        self.assertTrue(self.v_filha.ativo)


# ═════════════════════════════════════════════════════════════════════════════════════════
# N5 · Q50 — "Incluir de novo" aponta o "Desfazer a saída"
# ═════════════════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_0512_nucleo")
class TestN5PreviaApontaDesfazer(_Base0512):

    def setUp(self):
        super().setUp()
        # a volta conta como substituição: o plano aqui permite trocas (a recusa é outra prova)
        self.plano.with_context(gz_plano_sem_versao=marca_do_servidor()).sudo().write(
            {"trocas_max": 2})
        self.v_tit = self._titular("Titular Q50 0512")
        self.v_dep = self._dep(self.v_tit, "Dependente Q50 0512")
        # a saída pelo caminho do servidor (o efeito do termo de exclusão assinado: a marca
        # `gz_termos_desligados`, como `editar_r4._gz_efeito_exclusao`) — Q63/RA-2 (correção 2 da
        # obra 0512): a gravação direta de "ativo" pela recepção é a saída "por fora", registrada
        self.v_dep.sudo().with_context(
            gz_motivo="engano da recepção", gz_termos_desligados=marca_do_servidor()).write(
            {"ativo": False})

    def test_a_primeira_linha_e_o_desfazer_com_o_porque(self):
        previa = self.v_dep.gz_previa_confirmacao("volta")
        self.assertFalse(previa["erro"])
        primeira = previa["linhas"][0]
        self.assertIn("Desfazer a saída", primeira)
        for porque in ("sem taxa", "sem gastar troca", "sem recomeçar"):
            self.assertIn(porque, primeira)

    def test_com_recusa_o_desfazer_vem_antes_da_recusa(self):
        plano = self.v_tit.plano_id
        plano.with_context(gz_plano_sem_versao=marca_do_servidor()).sudo().write(
            {"quarentena_reinclusao_dias": 30})
        previa = self.v_dep.gz_previa_confirmacao("volta")
        self.assertTrue(previa["erro"].startswith("Se a saída de"), previa["erro"])
        self.assertIn("quarentena", previa["erro"])

    def test_sem_o_desfazer_possivel_a_previa_nao_o_aponta(self):
        """A saída deixou de ser o último fato do vínculo: o "Desfazer" do gestor recusaria."""
        self.Evento.sudo().create({
            "vinculo_id": self.v_dep.id, "paciente_id": self.v_dep.paciente_id.id,
            "titular_id": self.v_tit.paciente_id.id, "convenio_id": self.convenio.id,
            "tipo": "aceite", "motivo": "fato depois da saída (0512)"})
        previa = self.v_dep.gz_previa_confirmacao("volta")
        self.assertNotIn("Desfazer a saída", " ".join(previa["linhas"]) + previa["erro"])
        with self.assertRaises(UserError):
            self.v_dep.with_user(self.gestor).gz_desfazer_saida("engano")


# ═════════════════════════════════════════════════════════════════════════════════════════
# N6 — guarda da regra do dependente (família cancelada)
# ═════════════════════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_0512_nucleo")
class TestN6DepoisDaFamiliaCancelada(_Base0512):

    def test_ex_dependentes_viram_titular_ou_dependente_de_outro(self):
        v_tit = self._titular("Titular cancelado 0512")
        ana = self._dep(v_tit, "Ana ex-dependente 0512", nascimento=self._anos(26))
        bruno = self._dep(v_tit, "Bruno ex-dependente 0512", nascimento=self._anos(31))
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        self.assertFalse(ana.ativo or bruno.ativo, "o cancelamento derruba a família")
        # Ana vira titular de UC própria
        propria = self.Vinculo.with_user(self.recepcao).create({
            "paciente_id": ana.paciente_id.id, "convenio_id": self.convenio.id,
            "numero_identificacao": self._uc()})
        self.assertTrue(propria.ativo)
        self.assertEqual(propria.tipo_titularidade, "titular")
        # Bruno entra como dependente de OUTRO titular
        outro = self._titular("Outro titular 0512")
        entrou = self.Vinculo.with_user(self.recepcao).create({
            "paciente_id": bruno.paciente_id.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": outro.paciente_id.id,
            "numero_identificacao": outro.numero_identificacao})
        self.assertTrue(entrou.ativo)
