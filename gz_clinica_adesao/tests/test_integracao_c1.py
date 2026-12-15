# -*- coding: utf-8 -*-
"""Integração da onda c1 (INTC1, 17/10/2026; `pedidos_intc1.md` §A) — o que só existe com as quatro
tarefas juntas (FC1 identidade, FC2 conferência, FC3 mensagens e WhatsApp, FC4 página dos termos).

* A.7 — a TELA da confirmação do titular (FC1, A1): o Aprovar comum recusa quando o nome digitado
  não confere com o do cadastro que tem o CPF; o botão "É a mesma pessoa — aprovar" e a faixa
  "Nome não confere" ficam no formulário (que é da FC3), e o "Cadastro com este CPF" só para a
  recepção, o gestor e o admin. Pelo botão, como o cliente web, a secretária da unidade aprova.
* A.8 — UMA fonte para "número sem WhatsApp" e telefone fixo: o Whats MKT
  (`wl_conexao.numero_sem_whatsapp` / `telefone_fixo`). A FC1 dava QUALQUER 400 da Evolution por
  "este número não tem WhatsApp" (no código e no convite) — um 400 de outro motivo mandava trocar
  de número sem precisar; a regra estrita (só com `jid`/`exists`) é a da FC3.
* A.9 — o encerramento AUTOMÁTICO (M1, FC3) usava o momento "cancelado", que dizia "foi encerrado
  pela equipe": falso. O padrão diz "foi encerrado" e o motivo explica; a migração troca só o texto
  que a unidade não editou.
* Migração dos estados de produção (§B): com a configuração que a regra nova (A4, FC2) recusa e que
  já podia existir (S15: a secretária de A posta como responsável da B), o `-u` ABORTAVA ao
  recarregar `security/grupos.xml` (o XML regrava `implied_ids` do grupo, e a coerência disparava)
  — contra a decisão da post-30 (só o log). Na carga do módulo, a coerência vira aviso no log.

Vermelhos (falham em `c1-tarefas`): todos, menos o que estiver marcado "Guarda". O WhatsApp é
SEMPRE simulado (a resposta do provedor é escolhida pelo final do número).
"""
import importlib.util
import pathlib
import re
from unittest.mock import patch

from lxml import etree

from odoo.exceptions import UserError, ValidationError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tools import convert_file, mute_logger

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor, contato_de_teste

from ..models import adesao as modulo_adesao
from ..models import pagina_parados as modulo_parados
from ..models.mensagens import MOMENTOS
from .test_adesao import CPF_TITULAR, ENVIO
from .test_cadastro_titular import CPF_NOVO, _foto, _Pagina
from .termo_assinado import simular_termo_assinado
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

MIGRACAO = (pathlib.Path(__file__).parents[1] / "migrations" / "19.0.5.10.0"
            / "post-40-c1-mensagens.py")
#: um 400 da Evolution que NÃO é "número sem WhatsApp" (sem `jid` nem `exists`)
ERRO_400_OUTRO = ('Evolution API recusou o envio (400): {"status":400,"error":"Bad Request",'
                  '"response":{"message":["text is required"]}}')
#: o padrão do momento "cancelado" até a 1710b
CANCELADO_ANTIGO = ("{nome}, o seu {tipo_pedido} nº *{pedido}* foi encerrado pela equipe.\n"
                    "Motivo: {motivo}\n"
                    "Se quiser retomar, fale com a recepção da {unidade}.")


def _digitos(texto):
    return re.sub(r"\D", "", texto or "")


def _migracao():
    spec = importlib.util.spec_from_file_location("gz_adesao_intc1_post_40", MIGRACAO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_intc1")
class TestIntegracaoC1(_Pagina, HttpCase):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.respostas = {}           # final do número → resposta do provedor (padrão: "sent")

        def enviar(env, fone, texto, source=None, **kw):
            self.enviados.append((fone, texto))
            self.chamadas.append(dict(kw, fone=fone, texto=texto, source=source))
            for fim, resposta in self.respostas.items():
                if _digitos(fone).endswith(fim):
                    return dict(resposta)
            return {"status": "sent"}

        trava = patch(ENVIO, side_effect=enviar)
        trava.start()
        self.addCleanup(trava.stop)
        self.Adesao = self.env["gz.clinica.adesao"].sudo()
        self.Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()

    def _corpos(self, registro):
        registro.invalidate_recordset(["message_ids"])
        return " ".join(registro.message_ids.mapped("body"))

    # ── A.7: a tela de "É a mesma pessoa — aprovar" ──────────────────────
    def _pedido_nome_divergente(self):
        """O pré-cadastro que usa o cadastro de Joana (provado pelo celular dela, ou de antes desta
        versão) com o nome "Carlos" digitado — o cenário de FC1 `test_a1_nome_que_nao_confere`."""
        joana = self.env["res.partner"].create({
            "name": "Joana Prado Lima", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": CPF_NOVO,
            "phone": "+55 48 97777-0000"})
        vinculo = self.Vinculo.with_context(gz_transferencia=marca_do_servidor()).create({
            "paciente_id": joana.id, "convenio_id": self.coop.id, "tipo_titularidade": "titular",
            "numero_identificacao": "123456789", "ativo": False, "aguardando_aprovacao": True})
        foto = _foto().split(",", 1)[1]
        # Obra 0811 (ENG-CONTATO-4): o celular só entra no cadastro com a PROVA do pedido — o
        # código confirmado só neste celular, pelo WhatsApp (`celular_confirmado_wa`, sem e-mail).
        pedido = self.Adesao.create({
            "tipo": "cadastro", "estado": "pendente", "cpf": _digitos(CPF_NOVO),
            "convenio_id": self.coop.id, "company_id": self.unidade.id, "titular_id": joana.id,
            "titular_vinculo_id": vinculo.id, "t_nome": "Carlos Pereira Dias",
            "celular_confirmado_wa": True,
            "celular": "48991234567", "t_cep": "88830000", "t_endereco": "Rua das Flores",
            "t_numero": "120", "t_cidade": "Morro da Fumaça", "t_uf": "SC",
            "foto_conta": foto, "foto_documento": foto, "foto_selfie": foto})
        simular_termo_assinado(pedido)   # Q59: aprova com o termo assinado
        return pedido, joana, vinculo

    def _formulario(self, usuario):
        return etree.fromstring(self.env["gz.clinica.adesao"].with_user(usuario).get_view(
            view_type="form")["arch"])

    def test_a7_tela_mesma_pessoa_aprovar(self):
        """O formulário (da FC3) ganha o que a FC1 pediu: no lugar do Aprovar (que recusaria),
        "É a mesma pessoa — aprovar" com confirmação, a faixa "Nome não confere" e o "Cadastro
        com este CPF" só para a equipe. Pelo botão (call_button), a secretária da unidade aprova e
        a confirmação fica no histórico. c1-tarefas: nada disso no formulário."""
        pedido, joana, vinculo = self._pedido_nome_divergente()
        secretaria = new_test_user(
            self.env, login="intc1_secretaria", groups="gz_clinica_adesao.group_conferencia",
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        recepcao = new_test_user(
            self.env, login="intc1_recepcao", groups="base.group_user,gz_clinica.group_recepcao",
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        for usuario in (secretaria, recepcao):
            with self.subTest(usuario=usuario.login):
                arch = self._formulario(usuario)
                botoes = arch.xpath("//header/button[@name='action_gz_confirmar_titular']")
                self.assertEqual(len(botoes), 1, "o botão \"É a mesma pessoa — aprovar\"")
                [botao] = botoes
                self.assertEqual(botao.get("string"), "É a mesma pessoa — aprovar")
                self.assertTrue(botao.get("confirm"))
                for trecho in ("estado != 'pendente'", "termo_alerta", "not gz_titular_divergente"):
                    self.assertIn(trecho, botao.get("invisible"))
                [aprovar] = arch.xpath("//header/button[@name='action_aprovar']")
                self.assertIn("gz_titular_divergente", aprovar.get("invisible"),
                              "o Aprovar comum some quando o nome não confere")
                self.assertTrue(arch.xpath(
                    "//div[contains(@class, 'alert')][@invisible='not gz_titular_divergente']"
                    "[.//field[@name='gz_titular_divergente']]"), "a faixa \"Nome não confere\"")
        self.assertFalse(self._formulario(secretaria).xpath("//field[@name='cadastro_existente_id']"),
                         "a secretária não vê o \"Cadastro com este CPF\"")
        self.assertTrue(self._formulario(recepcao).xpath("//field[@name='cadastro_existente_id']"))
        # O que a tela dela mostra neste pedido (o campo calculado, lido por ela).
        [lido] = pedido.with_user(secretaria).read(["gz_titular_divergente"])
        self.assertIn('"Carlos Pereira Dias"', lido["gz_titular_divergente"])
        self.assertIn('"Joana Prado Lima"', lido["gz_titular_divergente"])
        # Pelo botão, como o cliente web.
        self.env.flush_all()
        self.authenticate(secretaria.login, secretaria.login)
        self.make_jsonrpc_request(
            "/web/dataset/call_button/gz.clinica.adesao/action_gz_confirmar_titular", {
                "model": "gz.clinica.adesao", "method": "action_gz_confirmar_titular",
                "args": [pedido.ids], "kwargs": {"context": {"allowed_company_ids": self.unidade.ids}}})
        self.env.invalidate_all()
        self.assertEqual(pedido.estado, "concluida")
        self.assertTrue(vinculo.ativo)
        self.assertIn("991234567", _digitos(joana.phone), "confirmado: o celular entra")
        self.assertIn("Confirmado por intc1_secretaria", self._corpos(pedido))

    # ── A.8: uma fonte para "número sem WhatsApp" e telefone fixo ─────────
    def test_a8_uma_fonte_no_whats_mkt(self):
        """O autoatendimento e a página CHAMAM as regras do Whats MKT — não têm cópia.
        c1-tarefas: três implementações (adesao.py, pagina_parados.py, wl_conexao.py)."""
        # Dentro do teste: em c1-tarefas o import falha AQUI (vermelho deste teste), não no pacote.
        from odoo.addons.whatsapp_mkt.models.wl_conexao import numero_sem_whatsapp, telefone_fixo
        self.assertIs(modulo_adesao.telefone_fixo, telefone_fixo)
        self.assertIs(modulo_adesao.numero_sem_whatsapp, numero_sem_whatsapp)
        self.assertIs(modulo_parados.telefone_fixo, telefone_fixo)
        self.assertFalse(hasattr(modulo_parados, "_fixo_brasileiro"), "sem cópia na página")
        self.assertFalse(hasattr(modulo_adesao, "_SEM_WHATSAPP"), "sem cópia da regra do 400")

    def test_a8_400_que_nao_e_do_numero_nao_manda_trocar_de_numero(self):
        """Um 400 da Evolution sem `jid`/`exists` (ex.: "text is required") é problema do envio,
        não do número: o código diz "tente de novo / fale com a recepção" e o convite diz que o
        WhatsApp da clínica não enviou — nunca "este número não tem WhatsApp". c1-tarefas: a FC1
        dava qualquer 400 por número sem WhatsApp."""
        self.respostas["999887766"] = {"status": "failed", "error": ERRO_400_OUTRO}
        r = self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=self.coop.id)
        self.assertTrue(r["ok"] and r["encontrado"], r)
        with patch("odoo.addons.gz_sign.models.gz_sign_codigo_canais.GzSignCodigoCanal._gz_email_despachar",
                   return_value={"ok": False, "fila": True, "erro": "FW2: e-mail fora"}):          # FW2: o e-mail também falha (nada saiu)
            c = self._rpc("/adesao/api/celular", email="titular.fw2@example.com")
        self.assertFalse(c["ok"])
        # FW2b (FW2-M1): CPF com cadastro — a frase não diz nada do cadastro, e manda tentar depois
        self.assertIn("Procure a recepção da sua unidade ou tente mais tarde", c["erro"])
        self.assertNotIn("não tem WhatsApp", c["erro"])
        self.assertNotIn("Não tenho mais esse número", c["erro"])
        mensagem = self.titular.action_gz_enviar_link_inclusao()["params"]["message"]
        self.assertNotIn("não tem WhatsApp", mensagem)
        self.assertIn("não conseguiu enviar agora", mensagem)
        # Guarda: o 400 COM o jid (o formato da Evolution v2) continua "não tem WhatsApp".
        self.respostas["999887766"] = {"status": "failed", "error": (
            'Evolution API recusou o envio (400): {"status":400,"error":"Bad Request","response":'
            '{"message":[{"jid":"5548999887766@s.whatsapp.net","exists":false}]}}')[:120]}
        mensagem = self.titular.action_gz_enviar_link_inclusao()["params"]["message"]
        self.assertIn("não tem WhatsApp", mensagem)

    def test_a8_fixo_e_o_mesmo_no_codigo_no_convite_e_na_aba(self):
        """Guarda: o mesmo telefone fixo é fixo nos três lugares — o código não vai ao provedor
        (A6: segue pela inclusão com "informe o seu celular"), o convite diz para ligar e a aba
        dos parados desabilita os botões."""
        contato_de_teste(self.titular, phone="+55 (48) 3434-5566")
        antes = len(self.chamadas)
        with self.assertRaisesRegex(UserError, "fixo, sem WhatsApp: ligue"):
            self.titular.action_gz_enviar_link_inclusao()
        self.assertEqual(len(self.chamadas), antes, "o fixo nem vai ao provedor")
        pedido = self.Adesao.create({
            "titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
            "convenio_id": self.coop.id, "company_id": self.unidade.id,
            "cpf": _digitos(self.titular.vat), "estado": "identificada"})
        numero, motivo = pedido._gz_parado_numero()
        self.assertFalse(numero)
        self.assertIn("Telefone fixo", motivo)

    # ── A.9: o encerramento automático não diz "pela equipe" ─────────────
    def test_a9_encerrado_sozinho_diz_so_encerrado_e_o_motivo(self):
        """M1 (FC3): o pedido sem assinatura há N dias se encerra sozinho com o momento
        "cancelado". O texto padrão dizia "foi encerrado pela equipe". c1-tarefas: dizia."""
        self.assertNotIn("pela equipe", MOMENTOS["cancelado"]["texto"])
        pedido = self.Adesao.create({
            "titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
            "convenio_id": self.coop.id, "company_id": self.unidade.id,
            "cpf": _digitos(self.titular.vat), "estado": "aguardando_assinatura",
            "celular": "48999887766"})
        pedido._gz_encerrar_sem_assinatura(30)
        self.assertEqual(pedido.estado, "cancelada")
        self.enviados.clear()
        self._rodar_fila()
        [texto] = [t for _f, t in self.enviados if pedido.name in t]
        self.assertIn("nº *%s* foi encerrado.\n" % pedido.name, texto)
        self.assertNotIn("pela equipe", texto)
        self.assertIn("Motivo: o prazo para assinar o termo terminou (30 dias sem assinatura)",
                      texto)

    def test_a9_migracao_troca_so_o_texto_padrao_antigo(self):
        """A post-40 da 19.0.5.10.0 troca o "cancelado" gravado com o padrão antigo; o texto que a
        unidade editou e o vazio ficam; rodar de novo não muda nada."""
        outra = self.env["res.company"].create({"name": "Unidade Vizinha INTC1"})
        terceira = self.env["res.company"].create({"name": "Unidade Terceira INTC1"})
        (self.unidade | outra | terceira)._gz_adesao_mensagens_garantir()
        Mensagem = self.env["gz.clinica.adesao.mensagem"].sudo()

        def cancelado(empresa):
            return Mensagem.search([("company_id", "=", empresa.id), ("momento", "=", "cancelado")])

        padrao, propria, vazia = cancelado(self.unidade), cancelado(outra), cancelado(terceira)
        editado = CANCELADO_ANTIGO.replace("Se quiser retomar", "Para retomar")
        for mensagem, texto in ((padrao, CANCELADO_ANTIGO), (propria, editado), (vazia, None)):
            self.env.cr.execute("UPDATE gz_clinica_adesao_mensagem SET texto_whatsapp = %s "
                                "WHERE id = %s", (texto, mensagem.id))
        self.env.invalidate_all()
        for _vez in range(2):
            with mute_logger("odoo.addons.gz_clinica_adesao.migracao"):
                _migracao().migrate(self.env.cr, "19.0.5.9.0")
            self.env.invalidate_all()
            self.assertEqual(padrao.texto_whatsapp, MOMENTOS["cancelado"]["texto"])
            self.assertNotIn("pela equipe", padrao.texto_whatsapp, "o padrão antigo foi trocado")
            self.assertEqual(propria.texto_whatsapp, editado, "o texto que a unidade editou fica")
            self.assertFalse(vazia.texto_whatsapp, "vazio já é o padrão (o novo)")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_intc1")
class TestCargaComConfiguracaoIncoerente(TransactionCase):
    """O `-u` da 1710b sobre um banco com a secretária responsável de uma unidade que ela não tem
    (S15 da auditoria funcional: era permitido até a c1). Achado da migração do clin_w9_1710a."""

    def test_recarregar_os_grupos_com_responsavel_incoerente_nao_aborta(self):
        """c1-tarefas: `convert_file` do grupos.xml levantava ValidationError (o deploy parava no
        `-u`, antes da post-30). Agora: aviso no log com o caminho; pela tela continua recusando."""
        unidade_a = self.env["res.company"].create({"name": "Unidade A (carga INTC1)"})
        unidade_b = self.env["res.company"].create({"name": "Unidade B (carga INTC1)"})
        grupo = self.env.ref("gz_clinica_adesao.group_conferencia")
        secretaria = new_test_user(
            self.env, login="intc1_sec_ferias", groups="gz_clinica_adesao.group_conferencia",
            company_id=unidade_a.id, company_ids=[(6, 0, unidade_a.ids)])
        # Como o banco já está (gravado antes da regra): responsável da B sem ter a B.
        self.env.cr.execute("INSERT INTO gz_adesao_resp_company_rel (company_id, user_id) "
                            "VALUES (%s, %s)", (unidade_b.id, secretaria.id))
        self.env.invalidate_all()
        with self.assertLogs("odoo.addons.gz_clinica_adesao.models.conferencia", "WARNING") as log:
            convert_file(self.env, "gz_clinica_adesao", "security/grupos.xml", {}, mode="update")
        self.assertIn("é responsável pelo autoatendimento de Unidade B (carga INTC1)",
                      "\n".join(log.output))
        self.assertIn(secretaria, grupo.all_user_ids, "nada mudou de lugar")
        # Guarda: fora da carga do módulo (a tela), a mesma gravação recusa, com o caminho.
        with self.assertRaisesRegex(ValidationError, "Empresas permitidas"):
            grupo.write({"implied_ids": [(4, self.env.ref("base.group_user").id)]})
