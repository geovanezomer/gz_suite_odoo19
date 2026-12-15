# -*- coding: utf-8 -*-
"""FF3c (19/10/2026, entrega 1910b): as marcas de fluxo são a SENTINELA do servidor.

Pendências A–D da FF3b (a classe da F2-M1, por outra porta): as marcas de fluxo eram chaves de
contexto com `True`, e a FF3 as fez valer só com `env.su` — mas um BOTÃO que eleva a `sudo` leva
junto o contexto de quem apertou, e a gravação chegava com `su` E com a marca forjada:
* A. "Cancelar contrato" com `gz_transferencia` → o dependente saía sem a "exclusão";
* B. a remessa "Desativar carteirinha" com `gz_transferencia` → idem;
* C. a aprovação da solicitação "convênio" do portal com `gz_transferencia` → sem a inclusão (e as
  regras do plano — trocas, quarentena — puladas);
* D. o vínculo CRIADO já "aceito" (o `write` travava, o `create` não) → multa cobrável sem prova.
E as marcas que nunca exigiram `sudo`: `gz_arquivar_pelo_vinculo` (arquivar o paciente com convênio
ativo) e `gz_adesao_nova` (o rótulo do histórico).

Agora o servidor marca com `with_context(chave=MARCA)` (`gz_clinica/models/gz_marcas.py`), e quem
confere exige o objeto (`is MARCA`): o JSON de uma RPC não o produz. As gravações de "pessoa" são da
RECEPÇÃO (ou do gestor) com o contexto que o cliente mandaria — o `call_kw` faz
`records.with_context(context)`, sem `sudo` (`odoo/service/model.py:92-93`). Os termos automáticos
(`gz_contratos_clinica`) e a aprovação do autoatendimento (`gz_clinica_adesao`) têm os seus testes.
Rodar: --test-tags gz_up_ff3c
"""
import base64
import copy
import json
import pickle
import xmlrpc.client

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import tagged

from .comum import docs_da_transferencia, marca_do_servidor
from .test_ff3_marcas_filiacao import _Familia

MEIOS_PROPRIOS = "meios próprios"
#: as marcas de fluxo (e as do núcleo), forjadas pelo cliente junto com o botão
FORJADAS = ({"gz_transferencia": True}, {"gz_cancelamento_registrado": True},
            {"gz_aceite_interno": True}, {"gz_adesao_nova": True},
            {"gz_arquivar_pelo_vinculo": True}, {"gz_termos_desligados": True},
            {"gz_termo_cascata": True}, {"gz_remessa": True}, {"gz_origem": "remessa"},
            {"install_mode": True}, {"import_file": True})
#: outras formas que o JSON e o XML-RPC produzem — nenhuma é a marca do servidor
FORMAS_DO_CLIENTE = (1, 1.0, "1", "True", "true", "MARCA", "<marca do servidor>", [True],
                     {"marca": True})


class _FamiliasFF3c(_Familia):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.n = 0

    def _familia(self, rotulo):
        """Titular (com o aceite registrado: a multa é cobrável) e um dependente, como o sistema
        os deixa."""
        type(self).n += 1
        uc = "UC-FF3C-%s-%02d" % (rotulo, self.n)
        titular = self._pessoa("Titular FF3c %s %02d" % (rotulo, self.n))
        v_tit = self.Vinculo.create({
            "paciente_id": titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": uc, "data_adesao": self.hoje - relativedelta(months=3)})
        v_tit.gz_registrar_aceite("presencial", "termo de teste FF3c")
        dep = self.Vinculo.create({
            "paciente_id": self._pessoa("Dependente FF3c %s %02d" % (rotulo, self.n),
                                        com_nomes=True).id,
            "convenio_id": self.convenio.id, "tipo_titularidade": "dependente",
            "titular_id": titular.id, "numero_identificacao": uc})
        return v_tit, dep

    def _cancelar_pela_tela(self, v_tit, usuario, contexto):
        self.env["gz.clinica.contrato.cancelar.wizard"].with_user(usuario).with_context(
            **contexto).create({"vinculo_id": v_tit.id, "motivo": "Mudou de cidade"}
                               ).action_confirmar()

    def _assert_familia_saiu(self, v_tit, dep):
        eventos = self._eventos(v_tit)
        self.assertFalse(v_tit.ativo)
        self.assertEqual(eventos.count("cancelamento"), 1, eventos)
        self.assertEqual(eventos.count("multa"), 1, eventos)
        self.assertFalse(dep.ativo, "a cascata leva o dependente")
        self.assertEqual(self._eventos(dep).count("exclusao"), 1,
                         "a saída do dependente fica no histórico")


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_ff3c")
class TestMarcaForjadaNoBotaoEmSudo(_FamiliasFF3c):
    """Casos A, B, C e as marcas sem `sudo`: a marca que o cliente manda com o botão não vale."""

    # ── A. "Cancelar contrato" (assistente, recepção; grava em `sudo`) ─────
    def test_a_cancelar_contrato_com_marca_forjada_registra_a_saida_da_familia(self):
        for contexto in ({},) + FORJADAS:
            with self.subTest(contexto=contexto):
                v_tit, dep = self._familia("A")
                self._cancelar_pela_tela(v_tit, self.recepcao, contexto)
                self._assert_familia_saiu(v_tit, dep)

    def test_a_marca_do_cliente_em_qualquer_forma_nao_vale(self):
        """Antes valia qualquer valor "verdadeiro"; agora nenhum que o cliente consiga escrever."""
        for valor in FORMAS_DO_CLIENTE:
            with self.subTest(valor=valor):
                v_tit, dep = self._familia("F")
                self._cancelar_pela_tela(v_tit, self.recepcao, {"gz_transferencia": valor})
                self._assert_familia_saiu(v_tit, dep)

    # ── B. remessa "Desativar carteirinha" (gestor; grava em `sudo`) ───────
    def test_b_remessa_com_marca_forjada_registra_a_saida(self):
        remessa = self.env["gz.clinica.convenio.remessa"].create(
            {"cooperativa_id": self.convenio.id, "competencia": "2026-10"})
        Linha = self.env["gz.clinica.convenio.remessa.linha"]
        for contexto in ({},) + FORJADAS:
            with self.subTest(contexto=contexto):
                v_tit, dep = self._familia("B")
                Linha.create({"remessa_id": remessa.id, "nome": dep.paciente_id.name,
                              "situacao": "cancelado", "carteirinha_id": dep.id}).with_user(
                    self.gestor).with_context(**contexto).action_gz_desativar_carteirinha()
                self.assertFalse(dep.ativo)
                saida = self.Evento.search([("vinculo_id", "=", dep.id), ("tipo", "=", "exclusao")])
                self.assertEqual(len(saida), 1, "a saída do dependente fica no histórico")
                self.assertIn("Cancelado pela cooperativa", saida.motivo)
                Linha.create({"remessa_id": remessa.id, "nome": v_tit.paciente_id.name,
                              "situacao": "cancelado", "carteirinha_id": v_tit.id}).with_user(
                    self.gestor).with_context(**contexto).action_gz_desativar_carteirinha()
                eventos = self._eventos(v_tit)
                self.assertFalse(v_tit.ativo)
                self.assertEqual(eventos.count("cancelamento"), 1, eventos)
                self.assertEqual(eventos.count("multa"), 1, eventos)

    # ── C. solicitação "convênio" do portal (recepção; grava em `sudo`) ────
    def test_c_solicitacao_do_portal_com_marca_forjada_nao_religa(self):
        """Onda 1 (P1, ODO-2): a solicitação do portal não religa mais o vínculo que já existe —
        vira o aviso à recepção ("Editar contrato"); nenhuma marca forjada muda isso."""
        for contexto in ({},) + FORJADAS:
            with self.subTest(contexto=contexto):
                v_tit, dep = self._familia("C")
                dep.write({"ativo": False})
                solicitacao = self.env["gz.clinica.solicitacao.cadastro"].sudo().create({
                    "paciente_id": dep.paciente_id.id, "solicitante_id": v_tit.paciente_id.id,
                    "tipo": "convenio", "convenio_id": self.convenio.id,
                    "numero_identificacao": v_tit.numero_identificacao})
                with self.assertRaisesRegex(UserError, "Editar contrato"):
                    solicitacao.with_user(self.recepcao).with_context(**contexto).action_aprovar()
                self.assertFalse(dep.ativo)
                self.assertEqual(solicitacao.estado, "pendente")
                self.assertEqual(self._eventos(dep), ["inclusao", "exclusao"])

    # ── as marcas que nunca exigiram `sudo` ───────────────────────────────
    def test_arquivar_com_marca_forjada_e_recusado(self):
        """`gz_arquivar_pelo_vinculo` vindo do cliente arquivava o paciente com convênio ativo (o
        vínculo seguia na mensalidade e na conferência da cooperativa)."""
        v_tit, dep = self._familia("Arq")
        for usuario in (self.recepcao, self.gestor):
            with self.subTest(usuario=usuario.login):
                with self.assertRaisesRegex(UserError, "tem convênio ativo"), \
                        self.env.cr.savepoint():
                    dep.paciente_id.with_user(usuario).with_context(
                        gz_arquivar_pelo_vinculo=True).write({"active": False})
                dep.paciente_id.invalidate_recordset()
                self.assertTrue(dep.paciente_id.active)
        # Guarda: quem SAI do convênio é arquivado pelo servidor, com a marca dele.
        dep.with_user(self.recepcao).write({"ativo": False})
        self.assertFalse(dep.paciente_id.active)

    def test_readesao_com_gz_adesao_nova_forjada_continua_readesao(self):
        """`gz_adesao_nova` só troca o rótulo da adesão ("Adesão pelo autoatendimento"), e só o
        autoatendimento o põe; a recepção que religa o titular é readesão no histórico."""
        # D6 (onda 1, 24/11/2026): o titular de um contrato encerrado não é religado pela lista
        # (`test_o1b_readesao.py`); quem ainda liga pela lista é o titular SEM histórico (legado).
        type(self).n += 1
        titular = self._pessoa("Titular FF3c Read %02d" % self.n)
        v_tit = self.Vinculo.sudo().with_context(gz_transferencia=marca_do_servidor()).create({
            "paciente_id": titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-FF3C-Read-%02d" % self.n, "ativo": False})
        v_tit.with_user(self.recepcao).with_context(gz_adesao_nova=True).write({"ativo": True})
        adesao = self.Evento.search([("vinculo_id", "=", v_tit.id), ("tipo", "=", "adesao")],
                                    order="id desc", limit=1)
        self.assertEqual(adesao.motivo, "Readesão")

    # ── guardas: os botões continuam como antes ────────────────────────────
    def test_guarda_transferencia_com_marca_forjada_continua_igual(self):
        for contexto in ({},) + FORJADAS:
            with self.subTest(contexto=contexto):
                v_tit, esposa = self._familia("T")
                filho = self.Vinculo.create({
                    "paciente_id": self._pessoa("Filho FF3c T %02d" % self.n, com_nomes=True).id,
                    "convenio_id": self.convenio.id, "tipo_titularidade": "dependente",
                    "titular_id": v_tit.paciente_id.id,
                    "numero_identificacao": v_tit.numero_identificacao})
                antes = {v.id: self._eventos(v) for v in (v_tit, esposa, filho)}
                # O2B (D7): o gestor transfere, com o motivo tipificado e os documentos
                self.env["gz.clinica.contrato.transferir.wizard"].with_user(
                    self.gestor).with_context(**contexto).create(dict({
                        "vinculo_id": v_tit.id, "novo_id": esposa.id, "antigo_fica": "sai",
                        "motivo": "Falecimento"}, **docs_da_transferencia())).action_confirmar()
                self.assertEqual(esposa.tipo_titularidade, "titular")
                self.assertEqual(filho.titular_id, esposa.paciente_id)
                self.assertTrue(esposa.ativo and filho.ativo)
                self.assertFalse(v_tit.ativo)
                self.assertEqual(esposa.aceite_estado, "aceito", "quem passa a responder assinou antes")
                depois = {v_tit.id: ["transferencia", "exclusao"],
                          esposa.id: ["transferencia", "aceite"], filho.id: ["transferencia"]}
                for vinculo in (v_tit, esposa, filho):
                    self.assertEqual(self._eventos(vinculo), antes[vinculo.id] + depois[vinculo.id],
                                     "sem cancelamento, multa ou entrada")


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_ff3c")
class TestVinculoNasceSemAceite(_FamiliasFF3c):
    """Pendência D: o `create` tem a mesma trava do `write` para os campos do aceite."""

    PDF = base64.b64encode(b"%PDF-1.4 termo de teste FF3c")

    def _criacoes(self):
        agora = fields.Datetime.now()
        return (
            {"aceite_estado": "aceito"},
            {"aceite_estado": "aceito", "aceite_em": agora, "aceite_metodo": "presencial",
             "aceite_evidencia": "Forjado no create"},
            {"aceite_em": agora}, {"aceite_metodo": "whatsapp"},
            {"aceite_evidencia": "Forjado no create"},
            {"aceite_documento": self.PDF, "aceite_documento_nome": "termo.pdf"},
            {"aceite_estado": "pendente"},          # como no `write`: o campo, não o valor
        )

    def _vals(self, rotulo, **extra):
        type(self).n += 1
        pessoa = self._pessoa("Titular Aceite FF3c %s %02d" % (rotulo, self.n))
        return dict({"paciente_id": pessoa.id, "convenio_id": self.convenio.id,
                     "numero_identificacao": "UC-FF3C-AC-%02d" % self.n}, **extra)

    def _sem_vinculo(self, vals):
        self.assertFalse(self.Vinculo.search([("paciente_id", "=", vals["paciente_id"])]))

    def test_d_criar_com_o_aceite_pela_rpc_e_recusado(self):
        for usuario in (self.recepcao, self.gestor):
            for criacao in self._criacoes():
                for contexto in ({}, {"gz_aceite_interno": True}):
                    with self.subTest(usuario=usuario.login, campos=sorted(criacao),
                                      contexto=contexto):
                        vals = self._vals("D", **criacao)
                        with self.assertRaisesRegex(UserError, MEIOS_PROPRIOS), \
                                self.env.cr.savepoint():
                            self.Vinculo.with_user(usuario).with_context(**contexto).create(vals)
                        self._sem_vinculo(vals)

    def test_d_criar_com_o_aceite_pelo_padrao_e_recusado(self):
        """O `default_` do contexto entra no `create` do ORM depois da conferência do `vals`."""
        vals = self._vals("Padrao")
        with self.assertRaisesRegex(UserError, MEIOS_PROPRIOS), self.env.cr.savepoint():
            self.Vinculo.with_user(self.recepcao).with_context(
                default_aceite_estado="aceito", default_aceite_metodo="presencial",
                default_aceite_evidencia="Forjado pelo padrão").create(vals)
        self._sem_vinculo(vals)

    def test_d_criar_com_o_aceite_pela_ficha_e_recusado(self):
        pessoa = self._pessoa("Titular Aceite FF3c Ficha")
        with self.assertRaisesRegex(UserError, MEIOS_PROPRIOS), self.env.cr.savepoint():
            pessoa.with_user(self.recepcao).write({"convenio_ids": [Command.create({
                "convenio_id": self.convenio.id, "numero_identificacao": "UC-FF3C-FICHA",
                "aceite_estado": "aceito", "aceite_metodo": "presencial",
                "aceite_evidencia": "Forjado pela ficha"})]})
        self.assertFalse(self.Vinculo.search([("paciente_id", "=", pessoa.id)]))

    def test_d_criar_com_o_aceite_em_sudo_sem_a_marca_e_recusado(self):
        """Nem um caminho do servidor cria com o aceite sem a marca (nenhum cria — grep)."""
        for contexto in ({}, {"gz_aceite_interno": True}):
            with self.subTest(contexto=contexto):
                vals = self._vals("Sudo", aceite_estado="aceito", aceite_metodo="presencial",
                                  aceite_evidencia="Sem a marca")
                with self.assertRaisesRegex(UserError, MEIOS_PROPRIOS), self.env.cr.savepoint():
                    self.Vinculo.sudo().with_context(**contexto).create(vals)
                self._sem_vinculo(vals)

    def test_guarda_vinculo_nasce_pendente_e_o_aceite_vem_pelos_meios_proprios(self):
        vals = self._vals("Guarda")
        vinculo = self.Vinculo.with_user(self.recepcao).create(vals)
        self.assertEqual(vinculo.aceite_estado, "pendente")
        self.assertEqual(vinculo.gz_calcular_multa(), (0.0, 0))
        self.env["gz.clinica.aceite.wizard"].with_user(self.recepcao).create({
            "vinculo_id": vinculo.id, "metodo": "presencial", "arquivo": self.PDF,
            "arquivo_nome": "termo_assinado.pdf"}).action_confirmar()
        self.assertEqual(vinculo.aceite_estado, "aceito")
        self.assertEqual(vinculo.aceite_metodo, "presencial")


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_ff3c")
class TestSentinelaDoServidor(_FamiliasFF3c):
    """A sentinela em si: o cliente não a produz, e ela passa intacta pelo ORM. (Na tag anterior,
    `gz_clinica/models/gz_marcas.py` não existe: estes testes não chegam a rodar.)"""

    def test_o_cliente_nao_produz_a_marca(self):
        from odoo.addons.gz_clinica.models.gz_marcas import _MarcaDoServidor, gz_marca
        MARCA = marca_do_servidor()
        for valor in (True, False, None, 0, 1, 1.0, "", "1", "True", "MARCA", repr(MARCA),
                      [True], {"marca": True}):
            # O que chega pela RPC é o que o cliente consegue escrever: JSON (`/web/dataset/call_kw`,
            # `/json/2`) ou XML-RPC (`addons/rpc/controllers/xmlrpc.py:133`).
            pelo_json = json.loads(json.dumps({"context": {"k": valor}}))["context"]
            pelo_xmlrpc = xmlrpc.client.loads(xmlrpc.client.dumps(
                ({"k": valor},), allow_none=True), use_datetime=True)[0][0]
            for contexto in (pelo_json, pelo_xmlrpc):
                with self.subTest(valor=valor, contexto=contexto):
                    self.assertFalse(gz_marca(contexto, "k"))
                    self.assertFalse(gz_marca(self.env(context=contexto), "k"))
        with self.assertRaises(TypeError):
            json.dumps({"k": MARCA})                      # nem vai ao cliente, nem volta dele
        self.assertTrue(gz_marca({"k": MARCA}, "k"))
        self.assertIs(_MarcaDoServidor(), MARCA, "uma instância só")
        self.assertIs(copy.copy(MARCA), MARCA)
        self.assertIs(copy.deepcopy({"k": MARCA})["k"], MARCA)
        self.assertIs(pickle.loads(pickle.dumps(MARCA)), MARCA)
        self.assertNotEqual(MARCA, True)
        self.assertNotEqual({"k": True}, {"k": MARCA})
        self.assertEqual(repr(MARCA), "<marca do servidor>")

    def test_a_marca_passa_intacta_pelo_orm(self):
        from odoo.addons.gz_clinica.models.gz_marcas import gz_marca
        MARCA = marca_do_servidor()
        _v_tit, dep = self._familia("ORM")
        base = dep.with_context(gz_teste_ff3c=MARCA)
        empresa = self.env["res.company"].create({"name": "Unidade FF3c"})
        caminhos = {
            "sudo()": base.sudo(), "sudo().sudo(False)": base.sudo().sudo(False),
            "with_user": base.with_user(self.recepcao),
            "with_user().sudo()": base.with_user(self.recepcao).sudo(),
            "with_company": base.with_company(empresa),
            "with_env(env(su=True))": base.with_env(base.env(su=True)),
            "with_context(outra=1)": base.with_context(outra=1),
            "with_context(contexto)": base.with_context(dict(base.env.context)),
            "env(context=…)": base.with_env(base.env(context=dict(base.env.context))),
            "browse": base.browse(dep.ids), "search": base.search([("id", "=", dep.id)]),
            "env[modelo]": base.env["res.partner"], "Many2one": base.titular_id,
            "One2many": base.paciente_id.convenio_ids, "filtered": base.filtered("ativo"),
            "mapped": base.mapped("paciente_id"),
        }
        for nome, registros in caminhos.items():
            with self.subTest(caminho=nome):
                self.assertIs(registros.env.context.get("gz_teste_ff3c"), MARCA)
                self.assertTrue(gz_marca(registros.env, "gz_teste_ff3c"))
        # O `Environment` reaproveita o ambiente de contexto IGUAL (`environments.py:75-77`): o do
        # cliente (`True`) nunca serve de ambiente do servidor.
        cliente = dep.with_context(gz_teste_ff3c=True)
        servidor = cliente.with_context(gz_teste_ff3c=MARCA)
        self.assertIsNot(cliente.env, servidor.env)
        self.assertIs(cliente.env.context["gz_teste_ff3c"], True)
        self.assertIs(servidor.env.context["gz_teste_ff3c"], MARCA)

    def test_caminhos_do_servidor_com_a_marca(self):
        """Quem marca de dentro: `sudo` + a sentinela vale; a sentinela fora do `sudo` não (defesa a
        mais: o servidor marca depois de conferir quem pede)."""
        MARCA = marca_do_servidor()
        # O caminho de gravação de sistema cria sem eventos (o legado).
        pessoa = self._pessoa("Legado FF3c Sentinela")
        legado = self.Vinculo.sudo().with_context(gz_transferencia=MARCA).create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-FF3C-LEG"})
        self.assertFalse(self._eventos(legado))
        # O aceite pelos meios próprios: `sudo` + a sentinela grava (e cria) com o aceite.
        criado = self.Vinculo.sudo().with_context(gz_aceite_interno=MARCA).create({
            "paciente_id": self._pessoa("Aceite FF3c Sentinela").id,
            "convenio_id": self.convenio.id, "numero_identificacao": "UC-FF3C-ACS",
            "aceite_estado": "aceito", "aceite_metodo": "presencial",
            "aceite_evidencia": "caminho do servidor"})
        self.assertEqual(criado.aceite_estado, "aceito")
        # Fora do `sudo`, nem a sentinela desliga as regras do vínculo.
        v_tit, dep = self._familia("Fora")
        dep.with_user(self.recepcao).with_context(gz_transferencia=MARCA).write({"ativo": False})
        self.assertEqual(self._eventos(dep).count("exclusao"), 1)
        # A marca do arquivamento é do servidor (sem exigir `sudo`): com ela, arquiva.
        dep.with_user(self.recepcao).write({"ativo": True})
        dep.paciente_id.with_context(gz_arquivar_pelo_vinculo=MARCA).write({"active": False})
        self.assertFalse(dep.paciente_id.active)
