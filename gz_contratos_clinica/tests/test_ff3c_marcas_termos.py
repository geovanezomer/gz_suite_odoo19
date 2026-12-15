# -*- coding: utf-8 -*-
"""FF3c (19/10/2026, entrega 1910b): as marcas que calam o termo automático são do servidor.

Pendências A–C da FF3b (`notas_f3b.md`, sonda `ff3b/sonda/`): a FF3 fez as marcas de
`_gz_termos_ignorar` valerem só com `env.su` — mas um BOTÃO que eleva a `sudo` leva junto o
contexto de quem apertou. Com qualquer uma das marcas (`import_file`, `gz_termos_desligados`,
`gz_transferencia`, `install_mode`, `gz_termo_cascata`, `gz_origem="remessa"`) no contexto:
* A. "Cancelar contrato" (recepção) → sem termo de cancelamento;
* B. a remessa "Desativar carteirinha" do titular (gestor) → idem;
* C. a aprovação da solicitação "convênio" do portal (recepção) → sem termo de inclusão.
Agora as marcas da suíte valem só com a sentinela do servidor (`gz_clinica/models/gz_marcas.py`;
a da remessa passou a ser `gz_remessa`); `install_mode` só para o usuário do sistema (a carga de
módulo); `import_file` só quando o usuário real é o administrador do sistema (a importação dele,
FF3b) — o `sudo` não troca o usuário.

As gravações de "pessoa" levam o contexto que o cliente mandaria (o `call_kw` faz
`records.with_context(context)`, sem `sudo`); `TestFF3cPelaRotaDoCliente` faz o mesmo pela rota de
verdade (`/web/dataset/call_kw` e `/web/dataset/call_button`). Rodar: --test-tags gz_up_ff3c
"""
from odoo import SUPERUSER_ID
from odoo.exceptions import UserError
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import docs_da_transferencia

from .test_ff3_marcas_termos import MAE, PAI, _CenarioTermosFF3
from .test_termos import _ligar_termos

#: as marcas que calavam o termo, forjadas pelo cliente junto com o botão
FORJADAS_TERMOS = ({"import_file": True}, {"gz_termos_desligados": True},
                   {"gz_transferencia": True}, {"install_mode": True},
                   {"gz_termo_cascata": True}, {"gz_origem": "remessa"}, {"gz_remessa": True})
#: as outras marcas de fluxo (não calam termo; forjadas, não mudam nada)
OUTRAS = ({"gz_cancelamento_registrado": True}, {"gz_aceite_interno": True},
          {"gz_adesao_nova": True}, {"gz_arquivar_pelo_vinculo": True})


class _TermosFF3c(_CenarioTermosFF3):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # O administrador do sistema da clínica: o gestor com "Administrador" (base.group_system).
        cls.admin = new_test_user(
            cls.env, login="ff3c_admin_termos",
            groups="base.group_user,gz_clinica.group_gestor,base.group_partner_manager,"
                   "base.group_system")

    def _familia(self, *nomes):
        v_tit = self._titular()
        deps = [self.Vinculo.create(self._linha_dep(v_tit, "%s FF3c %02d" % (nome, self.n)))
                for nome in (nomes or ("Dependente",))]
        return (v_tit, *deps)

    def _eventos(self, vinculo):
        return self.env["gz.clinica.vinculo.evento"].search(
            [("vinculo_id", "=", vinculo.id)], order="id").mapped("tipo")

    def _cancelar_pela_tela(self, v_tit, usuario, contexto):
        self.env["gz.clinica.contrato.cancelar.wizard"].with_user(usuario).with_context(
            **contexto).create({"vinculo_id": v_tit.id, "motivo": "Mudou de cidade"}
                               ).action_confirmar()

    def _assert_cancelamento_com_termo(self, v_tit, dep):
        self.assertFalse(v_tit.ativo)
        self.assertEqual(len(self._termos_do_titular(v_tit, "cancelamento")), 1,
                         "o termo de cancelamento nasce")
        self.assertFalse(dep.ativo)
        self.assertFalse(self._termos_do_dependente(dep, "exclusao"),
                         "o dependente cai dentro do cancelamento: sem termo avulso")
        self.assertIn("exclusao", self._eventos(dep))


@tagged("post_install", "-at_install", "gz_termos", "gz_up_ff3c")
class TestFF3cMarcasDosTermos(_TermosFF3c):

    # ── A. "Cancelar contrato" (assistente; grava em `sudo`) ─────────────
    def test_a_cancelar_contrato_com_marca_forjada_gera_o_termo(self):
        for contexto in ({},) + FORJADAS_TERMOS + OUTRAS:
            with self.subTest(contexto=contexto):
                v_tit, dep = self._familia()
                self._cancelar_pela_tela(v_tit, self.recepcao, contexto)
                self._assert_cancelamento_com_termo(v_tit, dep)

    def test_a_administrador_tambem_nao_forja_as_marcas(self):
        """No botão em `sudo`, nem o administrador do sistema cala o termo com as marcas da suíte ou
        `install_mode` — só a importação dele (`import_file`, FF3b) não manda termo."""
        for contexto in ({},) + tuple(c for c in FORJADAS_TERMOS if "import_file" not in c):
            with self.subTest(contexto=contexto):
                v_tit, dep = self._familia()
                self._cancelar_pela_tela(v_tit, self.admin, contexto)
                self._assert_cancelamento_com_termo(v_tit, dep)

    # ── B. remessa "Desativar carteirinha" (gestor; grava em `sudo`) ──────
    def test_b_remessa_com_marca_forjada(self):
        remessa = self.env["gz.clinica.convenio.remessa"].create(
            {"cooperativa_id": self.convenio.id, "competencia": "2026-10"})
        Linha = self.env["gz.clinica.convenio.remessa.linha"]
        for contexto in ({},) + FORJADAS_TERMOS + OUTRAS:
            with self.subTest(contexto=contexto):
                v_tit, dep = self._familia()
                Linha.create({"remessa_id": remessa.id, "nome": "Dependente",
                              "situacao": "cancelado", "carteirinha_id": dep.id}).with_user(
                    self.gestor).with_context(**contexto).action_gz_desativar_carteirinha()
                self.assertFalse(dep.ativo)
                self.assertFalse(self._termos_do_dependente(dep, "exclusao"),
                                 "a remessa não gera termo de exclusão (a marca do servidor)")
                self.assertIn("exclusao", self._eventos(dep))
                Linha.create({"remessa_id": remessa.id, "nome": "Titular",
                              "situacao": "cancelado", "carteirinha_id": v_tit.id}).with_user(
                    self.gestor).with_context(**contexto).action_gz_desativar_carteirinha()
                self.assertFalse(v_tit.ativo)
                self.assertEqual(len(self._termos_do_titular(v_tit, "cancelamento")), 1,
                                 "o titular sai pelo cancelamento do contrato, com o termo")

    # ── C. solicitação "convênio" do portal (recepção; grava em `sudo`) ───
    def test_c_solicitacao_convenio_com_marca_forjada_nao_religa_sem_termo(self):
        """Onda 1 (P1, ODO-2): a solicitação do portal não religa mais o vínculo que já existe
        (era o caminho em `sudo` que pulava o termo): vira o aviso à recepção ("Editar contrato",
        que gera o termo de inclusão). Nenhuma marca forjada muda isso."""
        for contexto in ({},) + FORJADAS_TERMOS + OUTRAS:
            with self.subTest(contexto=contexto):
                v_tit, dep = self._familia()
                dep.write({"ativo": False})
                antes = len(self._termos_do_dependente(dep, "adesao", "inclusao"))
                solicitacao = self.env["gz.clinica.solicitacao.cadastro"].sudo().create({
                    "paciente_id": dep.paciente_id.id, "solicitante_id": v_tit.paciente_id.id,
                    "tipo": "convenio", "convenio_id": self.convenio.id,
                    "numero_identificacao": v_tit.numero_identificacao})
                with self.assertRaisesRegex(UserError, "Editar contrato"):
                    solicitacao.with_user(self.recepcao).with_context(**contexto).action_aprovar()
                self.assertFalse(dep.ativo)
                self.assertEqual(len(self._termos_do_dependente(dep, "adesao", "inclusao")),
                                 antes, "nada nasce: a volta é pelo Editar contrato")
                self.assertEqual(self._eventos(dep).count("inclusao"), 1)

    # ── guardas ──────────────────────────────────────────────────────────
    def test_transferencia_com_marca_forjada_gera_a_adesao_ja_assinada(self):
        """O2B (D7): o gestor transfere com os documentos; o novo assinou antes — com ou sem marca
        forjada, a adesão dele nasce assinada em papel; nem cancelamento, nem exclusão."""
        for contexto in ({},) + FORJADAS_TERMOS + OUTRAS:
            with self.subTest(contexto=contexto):
                v_tit, esposa, filho = self._familia("Esposa", "Filho")
                self.env["gz.clinica.contrato.transferir.wizard"].with_user(
                    self.gestor).with_context(**contexto).create(dict({
                        "vinculo_id": v_tit.id, "novo_id": esposa.id, "antigo_fica": "sai",
                        "motivo": "Falecimento"}, **docs_da_transferencia())).action_confirmar()
                self.assertEqual(esposa.tipo_titularidade, "titular")
                adesao = self._termos_do_titular(esposa, "adesao")
                self.assertEqual(len(adesao), 1, "a adesão do novo titular continua")
                self.assertEqual(adesao.estado, "assinado", "assinada antes, em papel")
                self.assertEqual(esposa.aceite_estado, "aceito")
                self.assertFalse(self._termos_do_titular(v_tit, "cancelamento"))
                self.assertFalse(self._termos_do_dependente(filho, "exclusao"))
                self.assertFalse(self._termos_do_dependente(v_tit, "exclusao"))

    def test_guarda_importacao_do_administrador_sem_termo(self):
        """A importação do administrador (`load` com `import_file`, como o `base_import` chama, com
        o usuário que importa) não manda termo — FF3b. A da recepção manda."""
        campos = ["paciente_id/.id", "convenio_id/.id", "numero_identificacao"]
        for usuario, sem_termo in ((self.admin, True), (self.recepcao, False)):
            with self.subTest(usuario=usuario.login):
                type(self).n += 1
                pessoa = self._gz_paciente("Importado FF3c %02d" % self.n,
                                           email="i%02d@termos-ff3c.test" % self.n)
                resultado = self.Vinculo.with_user(usuario).with_context(import_file=True).load(
                    campos, [[str(pessoa.id), str(self.convenio.id), "UC-IFF3C-%02d" % self.n]])
                self.assertFalse(resultado["messages"], resultado["messages"])
                v_tit = self.Vinculo.browse(resultado["ids"])
                self.assertEqual(not self._termos_do_titular(v_tit, "adesao"), sem_termo)

    def test_guarda_carga_de_modulo_sem_termo(self):
        """A carga dos dados de um módulo (`install_mode`, posto pelo `convert.py`, com o usuário
        do sistema) não gera termo; o mesmo `install_mode` com outro usuário, sim."""
        self.assertEqual(self.env.uid, SUPERUSER_ID)
        carga = self.env(context=dict(self.env.context, install_mode=True))
        pessoa = self._gz_paciente("Carga FF3c", email="carga@termos-ff3c.test")
        v_tit = carga["gz.clinica.paciente.convenio"].create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-CFF3C"})
        dep = carga["gz.clinica.paciente.convenio"].create(self._linha_dep(
            v_tit, "Dependente Carga FF3c"))
        self.assertFalse(self._termos_do_titular(v_tit, "adesao"))
        self.assertFalse(self._termos_do_dependente(dep, "adesao", "inclusao"))
        v_tit.with_env(carga).write({"ativo": False})
        self.assertFalse(self._termos_do_titular(v_tit, "cancelamento"))
        # O administrador (uid ≠ do sistema) com `install_mode` no contexto: termo.
        v_adm = self.Vinculo.with_user(self.admin).with_context(install_mode=True).create({
            "paciente_id": self._gz_paciente("Admin Carga FF3c", email="adm@termos-ff3c.test").id,
            "convenio_id": self.convenio.id, "numero_identificacao": "UC-CFF3C-ADM"})
        self.assertEqual(len(self._termos_do_titular(v_adm, "adesao")), 1)


@tagged("post_install", "-at_install", "gz_termos", "gz_up_ff3c")
class TestFF3cPelaRotaDoCliente(HttpCase):
    """O caso A pela rota de verdade: o contexto que chega é o JSON que o cliente escreveu."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.set_registry_readonly_mode(False)
        env = cls.env
        _ligar_termos(env)
        convenio = env["res.partner"].create({
            "name": "Cooperativa (rota ff3c)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        env["gz.clinica.plano.comercial"].create({
            "name": "Plano rota ff3c", "convenio_id": convenio.id, "vigencia_inicio": "2020-01-01",
            "trocas_max": 50, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0})
        cls.recepcao = new_test_user(env, login="ff3c_recepcao_rota",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        titular = env["res.partner"].create({"name": "Titular Rota FF3c", "is_paciente": True,
                                             "email": "titular@rota-ff3c.test"})
        Vinculo = env["gz.clinica.paciente.convenio"]
        cls.v_tit = Vinculo.create({"paciente_id": titular.id, "convenio_id": convenio.id,
                                    "numero_identificacao": "UC-RFF3C"})
        cls.dep = Vinculo.create({
            "paciente_id": env["res.partner"].create({
                "name": "Dependente Rota FF3c", "is_paciente": True, "gz_nome_mae": MAE,
                "gz_nome_pai": PAI}).id,
            "convenio_id": convenio.id, "tipo_titularidade": "dependente",
            "titular_id": titular.id, "numero_identificacao": "UC-RFF3C"})

    def _rpc(self, rota, modelo, metodo, args, contexto):
        resposta = self.opener.post("%s%s/%s.%s" % (self.base_url(), rota, modelo, metodo), json={
            "id": 0, "jsonrpc": "2.0", "method": "call",
            "params": {"model": modelo, "method": metodo, "args": args,
                       "kwargs": {"context": contexto}}})
        resposta.raise_for_status()
        dados = resposta.json()
        self.assertNotIn("error", dados, dados.get("error"))
        return dados["result"]

    def test_a_cancelar_contrato_pela_rota_com_as_marcas_no_contexto(self):
        contexto = {"gz_transferencia": True, "gz_termos_desligados": True, "install_mode": True,
                    "import_file": True, "gz_termo_cascata": True, "gz_origem": "remessa",
                    "gz_remessa": True, "gz_cancelamento_registrado": True}
        self.env.flush_all()
        self.env.invalidate_all()           # a requisição usa o cache da transação do teste
        self.authenticate(self.recepcao.login, self.recepcao.login)
        modelo = "gz.clinica.contrato.cancelar.wizard"
        assistente = self._rpc("/web/dataset/call_kw", modelo, "create",
                               [{"vinculo_id": self.v_tit.id, "motivo": "Mudou de cidade"}],
                               contexto)
        self._rpc("/web/dataset/call_button", modelo, "action_confirmar", [[assistente]], contexto)
        self.env.invalidate_all()
        self.assertFalse(self.v_tit.ativo)
        self.assertFalse(self.dep.ativo)
        Contrato = self.env["gz.contrato"]
        self.assertEqual(Contrato.search_count([
            ("tipo_id", "=", self.env.ref("gz_contratos_clinica.tipo_termo_cancelamento").id),
            ("vinculo_id", "=", self.v_tit.id)]), 1, "o termo de cancelamento nasce")
        eventos = self.env["gz.clinica.vinculo.evento"].search(
            [("vinculo_id", "=", self.dep.id)]).mapped("tipo")
        self.assertIn("exclusao", eventos, "a saída do dependente fica no histórico")
