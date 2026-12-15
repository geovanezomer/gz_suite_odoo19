# -*- coding: utf-8 -*-
"""Onda 1 do ciclo do contrato, tarefa B (24/11/2026): C2/ODO-1 e a decisão D6 do dono.

* **D6** — religar pela lista o TITULAR de um contrato que já existiu é proibido. A mesma linha
  misturava dois contratos (`_gz_readesao` regravava adesão, início e plano) e reabria o aceite. A
  readesão é "Contrato novo" (linha nova), como o balcão e o site fazem. "Já existiu" = o vínculo tem
  no histórico algum evento além do "aceite" (`_gz_tem_contrato_anterior`): o "aceite" sozinho é o
  termo assinado antes da aprovação na linha que o pedido criou desligada.
* **C2** — nada se apaga do aceite. `gz_aceite_reabrir` gravava `aceite_documento: False`, e no
  Odoo 19 isso APAGA o anexo do campo (`fields_binary.py`, `write` → `unlink`): o termo assinado
  presencial — a prova da multa — sumia. Agora o documento vira um anexo solto do vínculo ("Aceite
  anterior — …"), que não se troca nem se apaga (`prontuario_inviolavel.py`).

Vermelhos contra o main 959b622: test_religar_titular_cancelado_pela_lista_e_recusado,
test_reabrir_preserva_o_documento_do_aceite, test_prova_preservada_nao_se_apaga_nem_se_troca,
test_solicitacao_do_portal_nao_religa_titular_cancelado. Guardas: a linha nova do pedido (site e
balcão) liga; o legado sem histórico liga; o caminho de sistema (`gz_transferencia`, a sentinela)
continua; a transferência de titularidade continua.
Rodar: --test-tags gz_o1b
"""
import base64

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase, docs_da_transferencia, marca_do_servidor
from .test_portal_agendar import _cpf

CONTRATO_NOVO = "Para voltar, faça um 'Contrato novo'"
PROVA = "prova do contrato"
CONTEUDO = b"%PDF-1.4 termo de adesao assinado a mao - o1b"
PDF = base64.b64encode(CONTEUDO)


@tagged("post_install", "-at_install", "gz_o1b")
class TestO1bReadesao(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.Anexo = cls.env["ir.attachment"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa Readesão (o1b)", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família 12 meses (o1b)", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "proporcional", "multa_percentual": 100.0,
            "trocas_max": 20, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0})
        cls.recepcao = new_test_user(cls.env, login="o1b_recepcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor = new_test_user(
            cls.env, login="o1b_gestor",
            groups="base.group_user,gz_clinica.group_gestor,base.group_partner_manager")
        cls.n = 0

    # ── fixtures (família COM CPF) ─────────────────────────────────────────
    def _pessoa(self, nome):
        type(self).n += 1
        return self._gz_paciente("%s o1b %02d" % (nome, self.n), vat=_cpf(731500000 + self.n),
                                 phone="4899999%04d" % self.n,
                                 gz_nome_mae="Mãe Readesão Souza", gz_nome_pai="Pai Readesão Souza")

    def _titular_com_aceite_presencial(self):
        pessoa = self._pessoa("Titular Readesão")
        vinculo = self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-O1B-%02d" % self.n,
            "data_adesao": self.hoje - relativedelta(months=3)})
        vinculo.with_user(self.recepcao).gz_registrar_aceite(
            "presencial", "Termo impresso e assinado (o1b)", documento=PDF,
            nome_documento="termo_assinado_o1b.pdf")
        self.assertEqual(vinculo.aceite_estado, "aceito")
        self.assertEqual(self._anexo_do_campo(vinculo).raw, CONTEUDO, "premissa: o documento")
        return vinculo

    def _anexo_do_campo(self, vinculo):
        return self.Anexo.sudo().search([
            ("res_model", "=", vinculo._name), ("res_field", "=", "aceite_documento"),
            ("res_id", "=", vinculo.id)])

    def _provas(self, vinculo):
        return self.Anexo.sudo().search([
            ("res_model", "=", vinculo._name), ("res_field", "=", False),
            ("res_id", "=", vinculo.id)])

    def _cancelar(self, vinculo):
        vinculo.with_user(self.recepcao).gz_cancelar_contrato("Mudou de cidade (o1b)")
        self.assertFalse(vinculo.ativo)

    def _adesoes(self, vinculo):
        return self.Evento.sudo().search([("vinculo_id", "=", vinculo.id), ("tipo", "=", "adesao")])

    # ── D6: religar pela lista é recusado ──────────────────────────────────
    def test_religar_titular_cancelado_pela_lista_e_recusado(self):
        """Aceite PRESENCIAL com documento → cancelar → religar na lista: recusa com o caminho
        ("Contrato novo"), e nada do contrato anterior muda — o anexo do aceite fica intacto."""
        vinculo = self._titular_com_aceite_presencial()
        self._cancelar(vinculo)
        inicio, adesoes = vinculo.data_inicio_contrato, self._adesoes(vinculo)
        for usuario in (self.recepcao, self.gestor):
            for ambiente in ("usuario", "sudo"):
                with self.subTest(usuario=usuario.login, ambiente=ambiente), \
                        self.env.cr.savepoint():
                    alvo = vinculo.with_user(usuario)
                    if ambiente == "sudo":
                        alvo = alvo.sudo()
                    with self.assertRaisesRegex(UserError, CONTRATO_NOVO):
                        alvo.write({"ativo": True})
        # pela ficha do paciente (a linha do convênio dentro do cadastro)
        with self.assertRaisesRegex(UserError, CONTRATO_NOVO), self.env.cr.savepoint():
            vinculo.paciente_id.with_user(self.recepcao).write(
                {"convenio_ids": [(1, vinculo.id, {"ativo": True})]})
        vinculo.invalidate_recordset()
        self.assertFalse(vinculo.ativo)
        self.assertEqual(vinculo.data_inicio_contrato, inicio)
        self.assertEqual(self._adesoes(vinculo), adesoes, "nenhuma adesão nova na linha antiga")
        self.assertEqual(vinculo.aceite_estado, "aceito", "o aceite anterior não reabre")
        self.assertEqual(self._anexo_do_campo(vinculo).raw, CONTEUDO,
                         "o termo assinado do contrato anterior continua no vínculo")
        self.assertTrue(vinculo._gz_tem_contrato_anterior())

    def test_solicitacao_do_portal_nao_religa_titular_cancelado(self):
        """A aprovação da "Solicitação de convênio" do portal (`portal_autonomia.py`, tarefa A)
        gravava `{"numero_identificacao", "ativo": True}` na linha antiga: readesão silenciosa. A
        regra do MODELO barra a gravação, seja qual for a tela que a faça."""
        vinculo = self._titular_com_aceite_presencial()
        self._cancelar(vinculo)
        adesoes = self._adesoes(vinculo)
        # a gravação exata que a aprovação faz (em `sudo`, sem a marca do servidor)
        with self.assertRaisesRegex(UserError, CONTRATO_NOVO), self.env.cr.savepoint():
            vinculo.with_user(self.recepcao).sudo().write(
                {"numero_identificacao": vinculo.numero_identificacao, "ativo": True})
        # e o botão de verdade: recusa (hoje) ou só avisa a recepção (tarefa A) — nunca religa
        self.env.user.group_ids = [(4, self.env.ref("gz_clinica.group_recepcao").id)]
        solicitacao = self.env["gz.clinica.solicitacao.cadastro"].create({
            "paciente_id": vinculo.paciente_id.id, "solicitante_id": vinculo.paciente_id.id,
            "tipo": "convenio", "convenio_id": self.convenio.id,
            "numero_identificacao": vinculo.numero_identificacao})
        try:
            with self.env.cr.savepoint():
                solicitacao.action_aprovar()
        except UserError as erro:
            # integração da onda 1: quem recusa a solicitação é a regra da tarefa A (o portal não
            # muda contrato existente), com a própria frase — as duas mandam ao "Contrato novo".
            self.assertIn("Contrato novo", str(erro))
        vinculo.invalidate_recordset()
        self.assertFalse(vinculo.ativo, "a solicitação do portal religou o titular cancelado")
        self.assertEqual(self._adesoes(vinculo), adesoes)
        self.assertEqual(self._anexo_do_campo(vinculo).raw, CONTEUDO)

    # ── C2: o documento do aceite não se apaga ────────────────────────────
    def test_reabrir_preserva_o_documento_do_aceite(self):
        """`gz_aceite_reabrir` (transferência, adesão do pedido) num vínculo com documento: o
        `ir.attachment` com o conteúdo original continua existindo, solto no vínculo."""
        vinculo = self._titular_com_aceite_presencial()
        self.assertFalse(self._provas(vinculo))
        vinculo.with_user(self.recepcao).gz_aceite_reabrir()
        vinculo.invalidate_recordset()
        self.assertEqual(vinculo.aceite_estado, "pendente")
        self.assertFalse(vinculo.aceite_documento, "o campo fica livre para o aceite novo")
        prova = self._provas(vinculo)
        self.assertEqual(len(prova), 1, "o documento do aceite anterior sumiu")
        self.assertEqual(prova.raw, CONTEUDO)
        self.assertTrue(prova.name.startswith("Aceite anterior"), prova.name)
        self.assertIn("Termo impresso e assinado", prova.name)
        self.assertIn("termo_assinado_o1b.pdf", prova.name)
        self.assertTrue(vinculo.paciente_id.message_ids.filtered(
            lambda m: "Aceite anterior preservado" in str(m.body or "")),
            "a ficha registra a preservação")
        # o aceite novo é registrado por cima, e o anterior continua
        vinculo.with_user(self.recepcao).gz_registrar_aceite(
            "presencial", "Termo novo (o1b)", documento=base64.b64encode(b"%PDF-1.4 novo"),
            nome_documento="termo_novo.pdf")
        self.assertEqual(self._anexo_do_campo(vinculo).raw, b"%PDF-1.4 novo")
        self.assertEqual(self._provas(vinculo), prova)
        self.assertEqual(prova.raw, CONTEUDO)

    def test_reabrir_sem_documento_nao_cria_anexo(self):
        """Guarda: aceite por código (sem documento) — nada a preservar."""
        pessoa = self._pessoa("Titular Sem Documento")
        vinculo = self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-O1B-SD-%02d" % self.n})
        vinculo.gz_registrar_aceite("codigo", "Código confirmado (o1b)")
        vinculo.with_user(self.recepcao).gz_aceite_reabrir()
        self.assertEqual(vinculo.aceite_estado, "pendente")
        self.assertFalse(self._provas(vinculo))

    def test_prova_preservada_nao_se_apaga_nem_se_troca(self):
        """O anexo solto do vínculo é prova do contrato: nem a recepção, nem o gestor, nem o
        `sudo` o apagam, trocam o conteúdo ou o mudam de registro. A válvula é a do expurgo legal
        (a sentinela do servidor)."""
        vinculo = self._titular_com_aceite_presencial()
        vinculo.with_user(self.recepcao).gz_aceite_reabrir()
        prova = self._provas(vinculo)
        self.assertTrue(prova)
        outro = self._pessoa("Outro Registro")
        tentativas = (
            ("unlink", None), ("write", {"datas": base64.b64encode(b"trocado")}),
            ("write", {"raw": b"trocado"}), ("write", {"res_id": outro.id}),
            ("write", {"res_model": "res.partner", "res_id": outro.id}),
            ("write", {"res_field": "aceite_documento"}),
        )
        for usuario in (self.recepcao, self.gestor, self.env.ref("base.user_admin")):
            for metodo, vals in tentativas:
                for elevar in (False, True):
                    with self.subTest(usuario=usuario.login, metodo=metodo, vals=vals,
                                      sudo=elevar), self.env.cr.savepoint():
                        alvo = prova.with_user(usuario)
                        if elevar:
                            alvo = alvo.sudo()
                        with self.assertRaisesRegex(UserError, PROVA):
                            if metodo == "unlink":
                                alvo.unlink()
                            else:
                                alvo.write(vals)
        # o valor do cliente (`True`) não abre a válvula; só a sentinela
        with self.assertRaisesRegex(UserError, PROVA), self.env.cr.savepoint():
            prova.sudo().with_context(gz_expurgo_retencao=True).unlink()
        prova.invalidate_recordset()
        self.assertEqual(prova.raw, CONTEUDO)
        self.assertEqual((prova.res_model, prova.res_id), (vinculo._name, vinculo.id))
        prova.sudo().with_context(gz_expurgo_retencao=marca_do_servidor()).unlink()
        self.assertFalse(prova.exists())

    def test_vinculo_com_prova_nao_se_apaga(self):
        """Guarda: o vínculo que guarda a prova tem histórico (o evento "aceite") e não se apaga —
        a prova não sai pela porta de trás (o `unlink` do registro levaria os anexos dele)."""
        vinculo = self._titular_com_aceite_presencial()
        vinculo.with_user(self.recepcao).gz_aceite_reabrir()
        with self.assertRaisesRegex(UserError, "não se apaga"):
            vinculo.unlink()
        self.assertTrue(self._provas(vinculo))

    # ── guardas: os caminhos legítimos continuam ───────────────────────────
    def test_linha_nova_do_pedido_liga_e_a_antiga_fica(self):
        """O caminho do site e do balcão (`gz_clinica_adesao`): a linha NOVA nasce desligada pelo
        caminho de sistema, recebe o aceite do termo assinado antes da aprovação e é ligada na
        aprovação com `gz_adesao_nova` — passa. A linha antiga (cancelada) não muda."""
        antigo = self._titular_com_aceite_presencial()
        self._cancelar(antigo)
        novo = self.Vinculo.sudo().with_context(gz_transferencia=marca_do_servidor()).create({
            "paciente_id": antigo.paciente_id.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "titular", "numero_identificacao": antigo.numero_identificacao,
            "ativo": False, "aguardando_aprovacao": True})
        novo = self.Vinculo.browse(novo.id)          # sem a marca da criação no contexto
        novo.with_user(self.recepcao).gz_registrar_aceite(
            "presencial", "Termo do contrato novo (o1b)", documento=PDF,
            nome_documento="termo_contrato_novo.pdf")
        novo.with_user(self.recepcao).sudo().with_context(
            gz_adesao_nova=marca_do_servidor(), gz_termos_desligados=marca_do_servidor()).write(
            {"ativo": True, "aguardando_aprovacao": False})
        self.assertTrue(novo.ativo)
        self.assertEqual(novo.data_inicio_contrato, self.hoje)
        # O2D (C8): ela já teve contrato encerrado neste convênio — é READESÃO
        self.assertEqual(self._adesoes(novo).motivo, "Readesão")
        self.assertEqual(self._provas(novo).raw, CONTEUDO,
                         "o termo assinado antes da aprovação fica preservado no vínculo novo")
        antigo.invalidate_recordset()
        self.assertFalse(antigo.ativo)
        self.assertEqual(antigo.aceite_estado, "aceito")
        self.assertEqual(self._anexo_do_campo(antigo).raw, CONTEUDO)

    def test_pre_cadastro_com_adesao_na_criacao_liga(self):
        """O pré-cadastro criado desligado SEM o caminho de sistema já registra a "adesao" na
        criação (o formato de `gz_clinica_adesao/tests/test_ff3c_aprovacao_marcas.py`): aguardando
        a aprovação e sem saída nenhuma, não é contrato anterior. Marcar "aguardando" num
        cancelado não abre a porta."""
        pessoa = self._pessoa("Titular Pre Cadastro")
        vinculo = self.Vinculo.sudo().create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "titular", "numero_identificacao": "UC-O1B-PRE-%02d" % self.n,
            "ativo": False, "aguardando_aprovacao": True})
        self.assertEqual(self._adesoes(vinculo).mapped("tipo"), ["adesao"])
        self.assertFalse(vinculo._gz_tem_contrato_anterior())
        vinculo.with_user(self.recepcao).sudo().with_context(
            gz_adesao_nova=marca_do_servidor()).write({"ativo": True, "aguardando_aprovacao": False})
        self.assertTrue(vinculo.ativo)
        # o cancelado "voltando a aguardar" continua barrado
        self._cancelar(vinculo)
        vinculo.sudo().write({"aguardando_aprovacao": True})
        with self.assertRaisesRegex(UserError, CONTRATO_NOVO):
            vinculo.with_user(self.recepcao).sudo().write({"ativo": True})

    def test_legado_sem_historico_liga(self):
        """O titular sem histórico nenhum (legado, importação) não é contrato anterior: ligar é a
        adesão de sempre."""
        pessoa = self._pessoa("Titular Legado")
        vinculo = self.Vinculo.sudo().with_context(gz_transferencia=marca_do_servidor()).create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-O1B-LEG-%02d" % self.n, "ativo": False})
        self.assertFalse(vinculo.evento_ids)
        vinculo.with_user(self.recepcao).write({"ativo": True})
        self.assertTrue(vinculo.ativo)
        self.assertEqual(len(self._adesoes(vinculo)), 1)

    def test_caminho_de_sistema_continua(self):
        """O caminho de gravação de sistema (a sentinela `gz_transferencia`) não passa pela regra —
        a futura "Desfazer cancelamento" do administrador usará ele. `True` vindo do cliente não
        abre."""
        vinculo = self._titular_com_aceite_presencial()
        self._cancelar(vinculo)
        with self.assertRaisesRegex(UserError, CONTRATO_NOVO), self.env.cr.savepoint():
            vinculo.with_user(self.recepcao).sudo().with_context(
                gz_transferencia=True).write({"ativo": True})
        vinculo.sudo().with_context(gz_transferencia=marca_do_servidor()).write({"ativo": True})
        self.assertTrue(vinculo.ativo)
        self.assertEqual(vinculo.aceite_estado, "aceito", "o sistema não reabre o aceite")

    def test_dependente_continua_religando(self):
        """Guarda: D6 é do TITULAR. O dependente que saiu volta pela lista (reinclusão)."""
        titular = self._titular_com_aceite_presencial()
        filho = self._pessoa("Filho Religado")
        dep = self.Vinculo.create({
            "paciente_id": filho.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": titular.paciente_id.id,
            "numero_identificacao": titular.numero_identificacao})
        dep.with_user(self.recepcao).write({"ativo": False})
        dep.with_user(self.recepcao).write({"ativo": True})
        self.assertTrue(dep.ativo)

    def test_transferencia_de_titularidade_continua(self):
        """Guarda: a transferência chama `gz_aceite_reabrir` no novo titular e segue."""
        titular = self._titular_com_aceite_presencial()
        esposa = self._pessoa("Esposa Nova Titular")
        dep = self.Vinculo.create({
            "paciente_id": esposa.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": titular.paciente_id.id,
            "numero_identificacao": titular.numero_identificacao})
        titular.gz_transferir_titularidade(dep, antigo_fica="sai", motivo="Separação (o1b)",
                                           **docs_da_transferencia("separacao"))
        dep.invalidate_recordset()
        self.assertEqual(dep.tipo_titularidade, "titular")
        self.assertTrue(dep.ativo)
        # O2B (D7): o novo titular assina ANTES — o aceite dele já nasce "aceito" com o termo
        self.assertEqual(dep.aceite_estado, "aceito")
        titular.invalidate_recordset()
        self.assertFalse(titular.ativo)
        self.assertEqual(self._anexo_do_campo(titular).raw, CONTEUDO,
                         "o termo do titular que saiu fica com ele")
