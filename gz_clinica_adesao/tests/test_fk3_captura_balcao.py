# -*- coding: utf-8 -*-
"""Captura pelo balcão: os botões "Capturar" do pedido (2010c, FK3; `decisao_k.md`, prompt do dono
2.4).

* A recepção (ou o gestor) da unidade do pedido grava a conta, o documento (frente; o verso só com
  RG) e a selfie pelo método do servidor `gz_capturar_foto`; a recepção de outra unidade, quem não
  tem papel e a secretária só da conferência, não — nem pelo Python, nem por RPC.
* Só as fotos do pedido (lista branca); o arquivo passa pela validação da página (sem EXIF, PDF só na
  conta e no documento, HEIC e falsos recusados); só antes da aprovação; só no cadastro novo.
* O histórico registra quem capturou e o quê (sem o arquivo); o contexto do cliente não entra na
  gravação; o que faltava é posto em dia (o link de documentos para de abrir quando nada falta).
* Fora de `sudo`, a equipe não grava as fotos pelo `write` genérico (o atalho que pulava tudo isso);
  o administrador continua podendo.
* J3-B1 (auditoria funcional da 2010c): as frases de arquivo recusado sem "de a" — "O PDF da conta
  de luz…", "do documento (CNH, RG ou CIN)…", para todos os campos e motivos.
* A tela: os botões aparecem para a equipe e não para a secretária; cada um devolve a ação
  `gz_clinica.captura_foto` com `res_model`, `res_id`, `field`, `modo` e `metodo` (contrato da FK1).

Os testes falham contra a tag `j3` (o método, os botões e as ações não existem)."""
import base64
import io
from unittest.mock import patch

from lxml import etree
from PIL import Image

from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase
from .test_conferencia import _Cenario
from .test_fj2_documentos import _heic, _jpeg_com_exif, _pdf

#: os botões do formulário e o que cada um abre (campo, modo da câmera guiada)
BOTOES = {
    "action_gz_capturar_conta": ("foto_conta", "fatura"),
    "action_gz_capturar_documento": ("foto_documento", "documento"),
    "action_gz_capturar_verso": ("foto_documento_verso", "documento"),
    "action_gz_capturar_selfie": ("foto_selfie", "rosto"),
}
FRASE_HISTORICO = "Capturado no balcão por"


def _b64(bruto):
    return base64.b64encode(bruto).decode()


def _jpeg(cor=(30, 120, 200), tamanho=(64, 48)):
    saida = io.BytesIO()
    Image.new("RGB", tamanho, cor).save(saida, format="JPEG", quality=90)
    return saida.getvalue()


class _CenarioCaptura(_Cenario):

    @classmethod
    def _montar_captura(cls):
        cls._montar()
        env = cls.env
        cls.recep_b = new_test_user(
            env, login="fk3_recepcao_b", name="Rui Recepção B",
            groups="base.group_user,gz_clinica.group_recepcao",
            company_id=cls.emp_b.id, company_ids=[(6, 0, cls.emp_b.ids)])
        cls.recep_a.name = "Rita Recepção A"
        cls.gestor_a = new_test_user(
            env, login="fk3_gestor_a", name="Gil Gestor A",
            groups="base.group_user,gz_clinica.group_gestor",
            company_id=cls.emp_a.id, company_ids=[(6, 0, cls.emp_a.ids)])
        cls.dupla_a = new_test_user(
            env, login="fk3_recepcao_conferencia_a", name="Dora Recepção e Conferência A",
            groups="base.group_user,gz_clinica.group_recepcao,gz_clinica_adesao.group_conferencia",
            company_id=cls.emp_a.id, company_ids=[(6, 0, cls.emp_a.ids)])
        cls.sem_papel = new_test_user(
            env, login="fk3_sem_papel_a", name="Sem Papel A", groups="base.group_user",
            company_id=cls.emp_a.id, company_ids=[(6, 0, cls.emp_a.ids)])
        cls.recep_ab = new_test_user(
            env, login="fk3_recepcao_ab", name="Ari Recepção A e B",
            groups="base.group_user,gz_clinica.group_recepcao",
            company_id=cls.emp_b.id, company_ids=[(6, 0, (cls.emp_a | cls.emp_b).ids)])

    @classmethod
    def _cadastro(cls, empresa=None, estado="pendente", tipo_documento="rg", **valores):
        """Um pedido de cadastro novo da unidade (A por padrão), sem nenhuma foto."""
        empresa = empresa or cls.emp_a
        titular, vinculo = ((cls.titular_a, cls.vinc_a) if empresa == cls.emp_a
                            else (cls.titular_b, cls.vinc_b))
        pedido = cls._pedido(titular, vinculo, empresa, estado=estado)
        pedido.sudo().write(dict({"tipo": "cadastro", "tipo_documento": tipo_documento,
                                  "t_nome": "Marina Balcão Lima"}, **valores))
        return pedido

    def _historico(self, pedido):
        pedido.invalidate_recordset(["message_ids"])
        return pedido.message_ids.filtered(lambda m: FRASE_HISTORICO in (m.body or ""))

    def _fotos(self, pedido):
        pedido.invalidate_recordset()
        return {campo: pedido[campo] for campo, _r in pedido.FOTOS}


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fk3")
class TestFk3CapturaBalcao(GzClinicaTestCase, _CenarioCaptura):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_captura()

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()

    def _capturar(self, usuario, pedido, campo, dado, empresas=None):
        empresas = empresas or pedido.company_id
        return pedido.with_user(usuario).with_context(
            allowed_company_ids=empresas.ids).gz_capturar_foto(campo=campo, dado=dado)

    # ── Quem grava ─────────────────────────────────────────────────────
    def test_recepcao_da_unidade_grava_as_quatro_fotos(self):
        pedido = self._cadastro()
        dados = {"foto_conta": _b64(_jpeg((200, 200, 200))),
                 "foto_documento": _b64(_jpeg((10, 200, 10))),
                 "foto_documento_verso": _b64(_jpeg((10, 10, 200))),
                 # com o prefixo `data:` também (o "Enviar arquivo" de antes mandava assim)
                 "foto_selfie": "data:image/jpeg;base64," + _b64(_jpeg((240, 180, 150)))}
        for campo, dado in dados.items():
            with self.subTest(campo=campo):
                self.assertIs(self._capturar(self.recep_a, pedido, campo, dado), True)
        fotos = self._fotos(pedido)
        for campo in dados:
            with self.subTest(gravado=campo):
                self.assertTrue(fotos[campo])
                imagem = Image.open(io.BytesIO(base64.b64decode(fotos[campo])))
                self.assertEqual(imagem.format, "JPEG")
        self.assertEqual(pedido.foto_conta_tipo, "imagem")
        self.assertEqual(pedido.foto_documento_tipo, "imagem")
        self.assertEqual(len(self._historico(pedido)), 4)

    def test_gestor_e_recepcao_que_confere_gravam(self):
        for usuario in (self.gestor_a, self.dupla_a):
            with self.subTest(usuario=usuario.login):
                pedido = self._cadastro()
                self._capturar(usuario, pedido, "foto_selfie", _b64(_jpeg()))
                self.assertTrue(self._fotos(pedido)["foto_selfie"])
                self.assertEqual(self._historico(pedido).author_id, usuario.partner_id)

    def test_recepcao_de_outra_unidade_nao_grava(self):
        pedido = self._cadastro()
        with self.assertRaises(AccessError):
            self._capturar(self.recep_b, pedido, "foto_selfie", _b64(_jpeg()), self.emp_b)
        # A recepção das duas unidades, com só a B marcada no seletor, também não grava na A.
        with self.assertRaises(AccessError):
            self._capturar(self.recep_ab, pedido, "foto_selfie", _b64(_jpeg()), self.emp_b)
        # E não força a A no seletor sem tê-la nas Empresas permitidas.
        with self.assertRaises(AccessError):
            self._capturar(self.recep_b, pedido, "foto_selfie", _b64(_jpeg()), self.emp_a)
        self.assertFalse(self._fotos(pedido)["foto_selfie"])
        self.assertFalse(self._historico(pedido))
        # Guarda: com a A marcada, a recepção das duas grava.
        self._capturar(self.recep_ab, pedido, "foto_selfie", _b64(_jpeg()), self.emp_a)
        self.assertTrue(self._fotos(pedido)["foto_selfie"])

    def test_sem_papel_e_secretaria_nao_gravam(self):
        pedido = self._cadastro()
        for usuario in (self.sem_papel, self.sec_a):
            with self.subTest(usuario=usuario.login), self.assertRaises(AccessError):
                self._capturar(usuario, pedido, "foto_selfie", _b64(_jpeg()))
        self.assertFalse(self._fotos(pedido)["foto_selfie"])
        self.assertFalse(self._historico(pedido))

    # ── O quê ──────────────────────────────────────────────────────────
    def test_campo_fora_da_lista_recusado(self):
        pedido = self._cadastro()
        nome = pedido.t_nome
        for campo in ("t_nome", "estado", "company_id", "docs_tokens", "foto_conta_tipo",
                      "image_1920", "", None, ["foto_selfie"], {"foto_selfie": 1}):
            with self.subTest(campo=campo), self.assertRaises(UserError):
                self._capturar(self.recep_a, pedido, campo, _b64(_jpeg()))
        pedido.invalidate_recordset()
        self.assertEqual(pedido.t_nome, nome)
        self.assertEqual(pedido.estado, "pendente")
        self.assertFalse(self._historico(pedido))

    def test_arquivo_invalido_recusado(self):
        pedido = self._cadastro()
        falso = b"\xff\xd8\xff\xe0" + b"\0" * 64          # só o cabeçalho de um JPEG
        casos = [
            ("foto_selfie", "isto não é base64 !!", "Não conseguimos ler"),
            ("foto_selfie", _b64(falso), "como imagem"),
            ("foto_selfie", _b64(_heic()), "formato da foto do iPhone"),
            ("foto_selfie", _b64(_pdf()), "como foto (o PDF vale só"),
            ("foto_documento_verso", _b64(_pdf()), "como foto (o PDF vale só"),
            ("foto_conta", _b64(_pdf(senha="1234")), "protegido por senha"),
            ("foto_documento", _b64(_pdf(paginas=11)), "páginas demais"),
            ("foto_selfie", "", "A foto não chegou"),
            ("foto_selfie", None, "A foto não chegou"),
            ("foto_selfie", {"dado": _b64(_jpeg())}, "A foto não chegou"),
        ]
        for campo, dado, frase in casos:
            with self.subTest(campo=campo, frase=frase):
                with self.assertRaises(UserError) as erro:
                    self._capturar(self.recep_a, pedido, campo, dado)
                self.assertIn(frase, str(erro.exception))
        self.assertFalse(any(self._fotos(pedido).values()))
        self.assertFalse(self._historico(pedido))

    def test_foto_sem_exif_e_pdf_na_conta(self):
        pedido = self._cadastro()
        self._capturar(self.recep_a, pedido, "foto_documento", _b64(_jpeg_com_exif()))
        imagem = Image.open(io.BytesIO(base64.b64decode(self._fotos(pedido)["foto_documento"])))
        self.assertFalse(dict(imagem.getexif()), "sem EXIF: nem GPS, nem aparelho")
        self.assertEqual(imagem.size, (20, 40), "na orientação certa")
        pdf = _pdf()
        self._capturar(self.recep_a, pedido, "foto_conta", _b64(pdf))
        self.assertEqual(base64.b64decode(self._fotos(pedido)["foto_conta"]), pdf)
        self.assertEqual(pedido.foto_conta_tipo, "pdf")
        self.assertIn("(PDF)", self._historico(pedido).sorted("id")[-1].body)

    def test_verso_so_com_rg(self):
        for tipo in ("cnh", "cin", False):
            with self.subTest(tipo=tipo):
                pedido = self._cadastro(tipo_documento=tipo)
                with self.assertRaises(UserError) as erro:
                    self._capturar(self.recep_a, pedido, "foto_documento_verso", _b64(_jpeg()))
                self.assertIn("só é pedido quando o documento é RG", str(erro.exception))
                with self.assertRaises(UserError):
                    pedido.with_user(self.recep_a).action_gz_capturar_verso()
                self.assertFalse(self._fotos(pedido)["foto_documento_verso"])

    def test_so_antes_da_aprovacao_e_so_no_cadastro(self):
        for estado in ("concluida", "cancelada", "identificando"):
            with self.subTest(estado=estado):
                pedido = self._cadastro(estado=estado)
                with self.assertRaises(UserError):
                    self._capturar(self.recep_a, pedido, "foto_selfie", _b64(_jpeg()))
                self.assertFalse(self._fotos(pedido)["foto_selfie"])
        for estado in ("identificada", "aguardando_assinatura", "pendente"):
            with self.subTest(guarda=estado):
                pedido = self._cadastro(estado=estado)
                self._capturar(self.recep_a, pedido, "foto_selfie", _b64(_jpeg()))
                self.assertTrue(self._fotos(pedido)["foto_selfie"])
        inclusao = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Davi Balcão Lima"])
        self.assertNotEqual(inclusao.tipo, "cadastro")
        with self.assertRaises(UserError):
            self._capturar(self.recep_a, inclusao, "foto_selfie", _b64(_jpeg()))

    # ── O histórico, o contexto e o que falta ──────────────────────────
    def test_historico_com_quem_capturou_sem_o_arquivo(self):
        pedido = self._cadastro()
        anexos_antes = self.env["ir.attachment"].sudo().search_count(
            [("res_model", "=", pedido._name), ("res_id", "=", pedido.id), ("res_field", "=", False)])
        self._capturar(self.recep_a, pedido, "foto_selfie", _b64(_jpeg()))
        mensagem = self._historico(pedido)
        self.assertEqual(len(mensagem), 1)
        self.assertEqual(mensagem.author_id, self.recep_a.partner_id)
        self.assertIn("Rita Recepção A", mensagem.body)
        self.assertIn("a selfie", mensagem.body)
        self.assertFalse(mensagem.attachment_ids, "o histórico não leva o arquivo")
        self.assertTrue(mensagem.subtype_id.internal, "nota interna")
        self.assertEqual(self.env["ir.attachment"].sudo().search_count(
            [("res_model", "=", pedido._name), ("res_id", "=", pedido.id),
             ("res_field", "=", False)]), anexos_antes)

    def test_contexto_do_cliente_nao_entra_na_gravacao(self):
        pedido = self._cadastro()
        forjado = {"gz_sem_crm": True, "tracking_disable": True, "mail_notrack": True,
                   "mail_create_nolog": True, "gz_termos_desligados": True,
                   "gz_transferencia": True, "default_estado": "concluida",
                   "allowed_company_ids": self.emp_a.ids}
        Adesao = type(self.env["gz.clinica.adesao"])
        contextos = []
        original = Adesao._gz_crm_sincronizar

        def espiao(registro):
            contextos.append(dict(registro.env.context))
            return original(registro)

        with patch.object(Adesao, "_gz_crm_sincronizar", autospec=True, side_effect=espiao):
            pedido.with_user(self.recep_a).with_context(**forjado).gz_capturar_foto(
                campo="foto_documento", dado=_b64(_jpeg()))
        self.assertTrue(contextos, "a gravação do documento põe o CRM em dia (gz_sem_crm do "
                                   "cliente não vale)")
        for contexto in contextos:
            self.assertFalse(set(contexto) & (set(forjado) - {"allowed_company_ids"}),
                             contexto)
        self.assertEqual(len(self._historico(pedido)), 1)
        self.assertEqual(pedido.estado, "pendente")

    def test_o_que_falta_fica_em_dia(self):
        # CNH: conta e documento já chegaram; a equipe pediu a selfie pelo link.
        pedido = self._cadastro(tipo_documento="cnh", foto_conta=_b64(_jpeg()),
                                foto_documento=_b64(_jpeg()))
        link = pedido.sudo()._gz_link_documentos(["foto_selfie"])
        token = link.rsplit("/", 1)[-1]
        self.assertTrue(pedido.sudo()._gz_docs_token_ok(token))
        self._capturar(self.recep_a, pedido, "foto_selfie", _b64(_jpeg()))
        pedido.invalidate_recordset()
        self.assertFalse(pedido.documentos_pendentes)
        self.assertFalse(pedido.docs_pedidos)
        self.assertFalse(pedido.sudo()._gz_docs_token_ok(token), "nada falta: o link não abre mais")
        self.assertFalse(pedido._gz_fotos_faltando())
        # RG sem o verso: a selfie capturada sai do pedido, o verso continua faltando.
        rg = self._cadastro(tipo_documento="rg", foto_conta=_b64(_jpeg()),
                            foto_documento=_b64(_jpeg()))
        link = rg.sudo()._gz_link_documentos(["foto_selfie"])
        self._capturar(self.recep_a, rg, "foto_selfie", _b64(_jpeg()))
        rg.invalidate_recordset()
        self.assertTrue(rg.documentos_pendentes)
        self.assertFalse(rg.docs_pedidos)
        self.assertTrue(rg.sudo()._gz_docs_token_ok(link.rsplit("/", 1)[-1]))
        self.assertEqual(rg._gz_fotos_faltando(), ["foto_documento_verso"])
        self._capturar(self.recep_a, rg, "foto_documento_verso", _b64(_jpeg()))
        rg.invalidate_recordset()
        self.assertFalse(rg.documentos_pendentes)

    def test_write_direto_das_fotos_recusado_fora_do_sudo(self):
        """O atalho: a recepção e o gestor têm ACL de escrita no pedido e gravavam as fotos pelo
        `write` genérico (sem validação, com EXIF, sem histórico). Agora só pelo método."""
        pedido = self._cadastro()
        exif = _b64(_jpeg_com_exif())
        for usuario in (self.recep_a, self.gestor_a, self.dupla_a):
            for vals in ({"foto_selfie": exif}, {"foto_conta": exif, "foto_conta_tipo": "pdf"},
                         {"foto_documento_tipo": "pdf"}, {"tipo_documento": "cnh"}):
                with self.subTest(usuario=usuario.login, campos=sorted(vals)):
                    with self.assertRaises(AccessError):
                        pedido.with_user(usuario).write(vals)
        pedido.invalidate_recordset()
        self.assertFalse(pedido.foto_selfie or pedido.foto_conta)
        self.assertEqual(pedido.tipo_documento, "rg")
        # Guardas: o resto do pedido segue como antes para a recepção; o administrador conserta.
        pedido.with_user(self.recep_a).write({"alertas": "Conferir no balcão."})
        admin = new_test_user(self.env, login="fk3_admin_a", groups="base.group_system",
                              company_id=self.emp_a.id, company_ids=[(6, 0, self.emp_a.ids)])
        pedido.with_user(admin).write({"tipo_documento": "cnh"})
        self.assertEqual(pedido.tipo_documento, "cnh")

    # ── A tela ─────────────────────────────────────────────────────────
    def _botoes(self, usuario):
        vista = self.env.ref("gz_clinica_adesao.gz_clinica_adesao_view_form")
        arch = self.env["gz.clinica.adesao"].with_user(usuario).get_view(
            vista.id, "form")["arch"]
        return {b.get("name"): b for b in etree.fromstring(arch).iter("button")
                if b.get("name") in BOTOES}

    def test_botoes_na_tela_so_para_a_equipe(self):
        for usuario in (self.recep_a, self.gestor_a, self.dupla_a):
            with self.subTest(usuario=usuario.login):
                botoes = self._botoes(usuario)
                self.assertEqual(set(botoes), set(BOTOES))
                for nome, botao in botoes.items():
                    self.assertEqual(botao.get("type"), "object")
                    self.assertEqual(botao.get("string"), "Capturar")
                    self.assertIn("estado not in ('identificada', 'aguardando_assinatura', "
                                  "'pendente')", botao.get("invisible"))
                self.assertIn("tipo_documento != 'rg'",
                              botoes["action_gz_capturar_verso"].get("invisible"))
        self.assertEqual(self._botoes(self.sec_a), {}, "a secretária não vê os botões")

    def test_botao_devolve_a_acao_da_camera_guiada(self):
        pedido = self._cadastro()
        for metodo, (campo, modo) in BOTOES.items():
            with self.subTest(botao=metodo):
                acao = getattr(pedido.with_user(self.recep_a), metodo)()
                self.assertEqual(acao["type"], "ir.actions.client")
                self.assertEqual(acao["tag"], "gz_clinica.captura_foto")
                self.assertEqual(acao["target"], "new")
                params = acao["params"]
                self.assertEqual(
                    {k: params[k] for k in ("res_model", "res_id", "field", "modo", "metodo")},
                    {"res_model": "gz.clinica.adesao", "res_id": pedido.id, "field": campo,
                     "modo": modo, "metodo": "gz_capturar_foto"})
                # O método que a ação chama existe, é público e recebe `campo` e `dado`.
                self.assertTrue(callable(getattr(pedido, params["metodo"])))
                self.assertFalse(params["metodo"].startswith("_"))
        for usuario, erro in ((self.sec_a, AccessError), (self.sem_papel, AccessError),
                              (self.recep_b, AccessError)):
            with self.subTest(usuario=usuario.login), self.assertRaises(erro):
                pedido.with_user(usuario).with_context(
                    allowed_company_ids=usuario.company_id.ids).action_gz_capturar_selfie()
        concluido = self._cadastro(estado="concluida")
        with self.assertRaises(UserError):
            concluido.with_user(self.recep_a).action_gz_capturar_selfie()


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fk3")
class TestFk3CapturaBalcaoRpc(HttpCase, _CenarioCaptura):
    """Pela porta de fora: `/web/dataset/call_kw`, como a câmera guiada chama (`orm.call`)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        # Como em test_isolamento: o registro de RPC do gz_mcp abre cursor de escrita.
        cls.set_registry_readonly_mode(False)
        cls._montar_captura()

    def _rpc(self, pedido, campo, dado, contexto=None):
        return self.make_jsonrpc_request(
            "/web/dataset/call_kw/gz.clinica.adesao/gz_capturar_foto",
            {"model": "gz.clinica.adesao", "method": "gz_capturar_foto", "args": [pedido.ids],
             "kwargs": {"campo": campo, "dado": dado,
                        "context": contexto or {"allowed_company_ids": pedido.company_id.ids}}})

    def test_rpc_sem_papel_recusado(self):
        pedido = self._cadastro()
        self.env.flush_all()
        forjado = {"allowed_company_ids": self.emp_a.ids, "gz_transferencia": True,
                   "gz_termos_desligados": True, "gz_sem_crm": True}
        for usuario in (self.sem_papel, self.sec_a, self.recep_b):
            for contexto in (None, forjado):
                with self.subTest(usuario=usuario.login, forjado=bool(contexto)):
                    self.authenticate(usuario.login, usuario.login)
                    if usuario == self.recep_b and contexto is None:
                        contexto = {"allowed_company_ids": self.emp_b.ids}
                    with self.assertRaises(JsonRpcException) as erro:
                        self._rpc(pedido, "foto_selfie", _b64(_jpeg()), contexto)
                    self.assertEqual(str(erro.exception), "odoo.exceptions.AccessError")
        self.env.invalidate_all()
        self.assertFalse(pedido.foto_selfie)
        self.assertFalse(self._historico(pedido))

    def test_rpc_write_e_web_save_das_fotos_recusados(self):
        pedido = self._cadastro()
        self.env.flush_all()
        self.authenticate(self.recep_a.login, self.recep_a.login)
        exif = _b64(_jpeg_com_exif())
        for metodo, args, kwargs in (
                ("write", [pedido.ids, {"foto_selfie": exif}], {}),
                ("web_save", [pedido.ids, {"foto_selfie": exif}],
                 {"specification": {"foto_selfie": {}}})):
            with self.subTest(metodo=metodo):
                with self.assertRaises(JsonRpcException) as erro:
                    self.make_jsonrpc_request(
                        "/web/dataset/call_kw/gz.clinica.adesao/%s" % metodo,
                        {"model": "gz.clinica.adesao", "method": metodo, "args": args,
                         "kwargs": dict(kwargs, context={
                             "allowed_company_ids": self.emp_a.ids})})
                self.assertEqual(str(erro.exception), "odoo.exceptions.AccessError")
        self.env.invalidate_all()
        self.assertFalse(pedido.foto_selfie)

    def test_rpc_da_recepcao_grava(self):
        pedido = self._cadastro()
        self.env.flush_all()
        self.authenticate(self.recep_a.login, self.recep_a.login)
        with self.assertRaises(JsonRpcException) as erro:
            self._rpc(pedido, "t_nome", _b64(_jpeg()))
        self.assertEqual(str(erro.exception), "odoo.exceptions.UserError")
        self.assertIs(self._rpc(pedido, "foto_selfie", _b64(_jpeg()),
                                {"allowed_company_ids": self.emp_a.ids, "gz_sem_crm": True,
                                 "tracking_disable": True}), True)
        self.env.invalidate_all()
        self.assertTrue(pedido.foto_selfie)
        self.assertEqual(self._historico(pedido).author_id, self.recep_a.partner_id)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fk3")
class TestFk3FrasesDoArquivo(GzClinicaTestCase):
    """J3-B1: "O PDF de a foto do documento…" — o rótulo de `FOTOS` já traz o artigo."""

    MOTIVOS = ("grande", "heic", "pdf_nao_aceito", "pdf_senha", "pdf_corrompido", "pdf_paginas",
               "imagem")

    def test_frases_sem_de_a_em_todos_os_campos(self):
        Adesao = self.env["gz.clinica.adesao"]
        for campo, rotulo in Adesao.FOTOS:
            for motivo in self.MOTIVOS:
                for aceita_pdf in (False, True):
                    with self.subTest(campo=campo, motivo=motivo, aceita_pdf=aceita_pdf):
                        frase = Adesao._gz_frase_arquivo_recusado(motivo, rotulo, aceita_pdf)
                        for errado in (" de a ", " de o ", " de as ", " de os ", "PDF de a"):
                            self.assertNotIn(errado, frase)

    def test_frases_do_pdf(self):
        Adesao = self.env["gz.clinica.adesao"]
        rotulos = dict(Adesao.FOTOS)
        esperado = {
            ("foto_conta", "pdf_senha"):
                "O PDF da conta de luz está protegido por senha. Envie o PDF sem senha ou uma foto.",
            ("foto_documento", "pdf_senha"):
                "O PDF do documento (CNH, RG ou CIN) está protegido por senha. Envie o PDF sem "
                "senha ou uma foto.",
            ("foto_conta", "pdf_corrompido"):
                "Não conseguimos abrir o PDF da conta de luz: o arquivo parece danificado. Envie "
                "de novo ou mande uma foto.",
            ("foto_documento", "pdf_corrompido"):
                "Não conseguimos abrir o PDF do documento (CNH, RG ou CIN): o arquivo parece "
                "danificado. Envie de novo ou mande uma foto.",
            ("foto_conta", "pdf_paginas"):
                "O PDF da conta de luz tem páginas demais (até 10). Envie só o documento pedido.",
            ("foto_documento", "pdf_paginas"):
                "O PDF do documento (CNH, RG ou CIN) tem páginas demais (até 10). Envie só o "
                "documento pedido.",
            ("foto_documento_verso", "pdf_senha"):
                "O PDF do verso do RG está protegido por senha. Envie o PDF sem senha ou uma foto.",
            ("foto_selfie", "pdf_corrompido"):
                "Não conseguimos abrir o PDF da selfie: o arquivo parece danificado. Envie de novo "
                "ou mande uma foto.",
        }
        for (campo, motivo), frase in esperado.items():
            with self.subTest(campo=campo, motivo=motivo):
                self.assertEqual(
                    Adesao._gz_frase_arquivo_recusado(motivo, rotulos[campo], True), frase)
        # Pelo caminho de verdade (a página e o balcão usam o mesmo `_gz_arquivo_valido`).
        with self.assertRaises(UserError) as erro:
            Adesao._gz_arquivo_valido(_b64(_pdf(senha="1234")), rotulos["foto_conta"],
                                      campo="foto_conta")
        self.assertEqual(str(erro.exception), esperado[("foto_conta", "pdf_senha")])
        # Rótulo sem artigo: "de …".
        self.assertEqual(Adesao._gz_do_arquivo("comprovante"), "de comprovante")
