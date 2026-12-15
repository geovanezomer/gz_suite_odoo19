# -*- coding: utf-8 -*-
"""Cadastro de TITULAR pela página, de ponta a ponta (02/10/2026).
O WhatsApp é SEMPRE simulado.

Upgrade do autoatendimento (AD2C, onda a2, 15/10/2026; decisao_admin §3 e §4.4): a selfie nunca
vira a foto do contato (e a migração tira as que viraram), vários links de documentos valem ao
mesmo tempo, documento recebido avisa os responsáveis e recomeça o prazo, o convite da ficha sai
com o texto da unidade e a linha de SAIR, e o lead nasce com o vendedor da unidade. Os testes da
classe `TestCadastroAD2C` falham contra a tag `adesao_w1`.

Os testes antigos deste arquivo seguem os contratos da onda a2: as mensagens do processo saem
pela FILA (`_cron_envios`, com a janela da unidade aberta o dia todo), o código pode vir entre
asteriscos e a página é aberta com um navegador de verdade (o `python-requests` é robô)."""
import base64
import importlib.util
import io
import json
import pathlib
import re
from datetime import timedelta
from unittest.mock import patch

from psycopg2.errors import SerializationFailure

from odoo import fields
from odoo.api import Environment
from odoo.exceptions import UserError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tests.common import freeze_time

from odoo.addons.gz_clinica.tests.comum import contato_de_teste
from odoo.tools import mute_logger

from ..models.mensagens import RODAPE_CAPTACAO, RODAPE_PROCESSO
from .test_adesao import CPF_TITULAR, ENVIO, _Base
from odoo.addons.gz_clinica.tests.fabrica import cpf_do_nome as cpf_de_teste
from .fabrica import simular_termo_assinado
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO

CPF_NOVO = "390.533.447-05"
DADOS_TITULAR = {
    "nome": "Carlos Pereira Dias", "nascimento": "1985-04-12", "sexo": "M",
    "email": "carlos@example.com", "cep": "88830-000", "endereco": "Rua das Flores",
    "numero": "120", "complemento": "", "bairro": "Centro", "cidade": "Morro da Fumaça",
    "uf": "SC", "uc": "123456789"}
#: um navegador de celular: o `python-requests` do HttpCase é tratado como robô nas páginas
NAVEGADOR = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like "
                           "Gecko) Chrome/126.0 Mobile Safari/537.36"}
MIGRACAO_SELFIE = (pathlib.Path(__file__).parents[1] / "migrations" / "19.0.5.8.0"
                   / "post-30-selfie.py")
FUSO = "America/Sao_Paulo"


def _foto(cor=(200, 120, 80)):
    """Uma imagem de verdade: o campo de imagem do contato a processa."""
    from PIL import Image
    saida = io.BytesIO()
    Image.new("RGB", (12, 12), cor).save(saida, format="JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(saida.getvalue()).decode()


def _migracao_selfie():
    spec = importlib.util.spec_from_file_location("gz_adesao_ad2c_post_30", MIGRACAO_SELFIE)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


class _Pagina(_Base):
    """A página do autoatendimento por RPC, com o WhatsApp simulado (vem antes do HttpCase na
    herança: o `setUp` daqui chama o dele)."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.titular, self.vinculo = self._cenario(self.env)
        self.coop = self.vinculo.convenio_id
        self.unidade = self.coop.convenio_company_id
        self.unidade.partner_id.tz = FUSO
        # A fila respeita a janela local da unidade (8h–20h): aberta o dia todo, o teste não
        # depende da hora em que roda.
        self.unidade.write({"gz_adesao_janela_inicio": 0.0, "gz_adesao_janela_fim": 24.0})
        self.enviados = []
        self.chamadas = []

        def enviar(env, fone, texto, source=None, **kw):
            self.enviados.append((fone, texto))
            self.chamadas.append(dict(kw, fone=fone, texto=texto, source=source))
            return {"status": "sent"}

        trava = patch(ENVIO, side_effect=enviar)
        trava.start()
        self.addCleanup(trava.stop)

    def _rpc(self, url, **params):
        r = self.url_open(url, data=json.dumps({"jsonrpc": "2.0", "method": "call",
                                                 "params": params}),
                          headers={"Content-Type": "application/json"})
        return r.json()["result"]

    def _codigo(self):
        """O código de 6 dígitos da última mensagem (o texto novo o põe entre asteriscos)."""
        return re.search(r"(?<!\d)(\d{6})(?!\d)", self.enviados[-1][1]).group(1)

    def _rodar_fila(self):
        """A rotina da fila de mensagens (as do processo saem por ela)."""
        self.env["gz.clinica.adesao"]._cron_envios()

    def _textos(self, trecho):
        return [t for _f, t in self.enviados if trecho in t]

    def _ate_o_formulario(self, encontrado=False):
        """Até o formulário com o celular (48) 99123-4567. `encontrado` (onda c1, A1): o CPF já
        tem cadastro COM celular — a página oferece o celular dele, e a pessoa responde "Não
        tenho mais esse número" digitando o novo."""
        r = self._rpc("/adesao/api/identificar", cpf=CPF_NOVO, convenio_id=self.coop.id)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["encontrado"], encontrado)
        if not encontrado:
            self.assertIn("cadastro digital", r["aviso"])
        c = self._rpc("/adesao/api/celular", email="titular.fw2@example.com", celular="(48) 99123-4567")
        self.assertTrue(c["ok"], c)
        self.assertIn("991234567", self.enviados[-1][0].replace("-", "").replace(" ", ""))
        info = self._rpc("/adesao/api/codigo", codigo=self._codigo())
        self.assertTrue(info["cadastro"])
        self.assertEqual(info["valor_titular"], 36.0)
        return info

    def _adesao(self):
        return self.env["gz.clinica.adesao"].sudo().search([("cpf", "=", "39053344705")],
                                                           order="id desc", limit=1)


@tagged("post_install", "-at_install", "gz_adesao")
class TestCadastroTitularPagina(_Pagina, HttpCase):

    def test_cadastro_completo_nasce_pendente_e_sem_taxa(self):
        self._ate_o_formulario()
        dados = dict(DADOS_TITULAR, foto_conta=_foto(), foto_documento=_foto(), foto_selfie=_foto())
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dados)["ok"])
        dep = {"nome": "Lia Pereira Dias", "data_nascimento": "2016-05-10", "parentesco": "filho",
               "sexo": "F", "cpf": cpf_de_teste("Lia Pereira Dias"), "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}
        r = self._rpc("/adesao/api/enviar", dependentes=[dep], aceite=True)
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["cadastro"])
        adesao = self._adesao()
        self.assertEqual(adesao.tipo, "cadastro")
        titular = adesao.titular_id
        self.assertTrue(titular.gz_cadastro_pendente)
        self.assertFalse(titular.is_paciente, "só vira paciente na aprovação")
        self.assertEqual(titular.zip, "88830-000")
        vinculo = adesao.titular_vinculo_id
        self.assertFalse(vinculo.ativo)
        self.assertTrue(vinculo.aguardando_aprovacao)
        self.assertEqual(vinculo.numero_identificacao, "123456789")
        self.assertFalse(vinculo.evento_ids, "nem evento nem taxa antes da aprovação")
        self.assertEqual(len(adesao.vinculo_ids), 1)
        self.assertIn(adesao.estado, ("aguardando_assinatura", "pendente"))
        # Aprovação (o termo assinado é simulado): titular e dependente ativos.
        adesao.write({"estado": "pendente", "contrato_id": False})
        simular_termo_assinado(adesao)   # Q59: aprova com o termo assinado
        adesao.action_aprovar()
        self.assertTrue(titular.is_paciente)
        self.assertFalse(titular.gz_cadastro_pendente)
        self.assertTrue(vinculo.ativo)
        self.assertTrue(adesao.vinculo_ids.ativo)
        self.assertIn("autoatendimento", " ".join(vinculo.evento_ids.mapped("motivo")).lower())
        self._rodar_fila()                        # onda a2: o "aprovado" sai pela fila
        self.assertTrue(self._textos("foi aprovado"))

    def test_recusa_nao_deixa_nada_na_base(self):
        self._ate_o_formulario()
        dados = dict(DADOS_TITULAR, foto_conta=_foto(), foto_documento=_foto(), foto_selfie=_foto())
        self._rpc("/adesao/api/titular", dados=dados)
        self.assertTrue(self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)["ok"],
                        "dependentes são opcionais no cadastro")
        adesao = self._adesao()
        titular = adesao.titular_id
        adesao.action_cancelar()
        self.assertFalse(titular.active, "o titular criado sai da base")
        self.assertFalse(adesao.titular_vinculo_id.ativo)

    def test_validacoes_do_titular(self):
        self.unidade.gz_adesao_pedir_selfie = True     # FM2: a selfie só com a chave da unidade
        self._ate_o_formulario()
        menor = dict(DADOS_TITULAR, nascimento="2015-01-01", foto_conta=_foto(),
                     foto_documento=_foto(), foto_selfie=_foto())
        self.assertIn("maior de idade", self._rpc("/adesao/api/titular", dados=menor)["erro"])
        sem_selfie = dict(DADOS_TITULAR, foto_conta=_foto(), foto_documento=_foto())
        self.assertIn("selfie", self._rpc("/adesao/api/titular", dados=sem_selfie)["erro"])
        r = self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)
        self.assertFalse(r["ok"], "sem os dados do titular, não envia")

    def test_troca_de_celular_vai_marcada(self):
        r = self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=self.coop.id)
        self.assertTrue(r["encontrado"])
        self._rpc("/adesao/api/celular", email="titular.fw2@example.com", celular="(48) 98888-1111")
        self.assertIn("988881111", self.enviados[-1][0].replace("-", "").replace(" ", ""),
                      "o código vai ao número NOVO")
        info = self._rpc("/adesao/api/codigo", codigo=self._codigo())
        self.assertTrue(info["ok"], info)
        self.assertTrue(info["dados"]["trocou"])
        adesao = self.env["gz.clinica.adesao"].sudo().search(
            [("cpf", "=", "52998224725")], order="id desc", limit=1)
        self.assertTrue(adesao.troca_celular)
        self.assertIn("Trocou de celular", adesao.alertas)

    def test_cpf_de_dependente_e_pedido_em_andamento(self):
        filho = self.env["res.partner"].create({"name": "Téo Souza Lima", "is_paciente": True,
                                                "data_nascimento": NASCIMENTO_ADULTO,
                                                "vat": "111.444.777-35"})
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": filho.id, "convenio_id": self.coop.id, "tipo_titularidade": "dependente",
            "titular_id": self.titular.id, "numero_identificacao": "UC-AUTO"})
        r = self._rpc("/adesao/api/identificar", cpf="111.444.777-35", convenio_id=self.coop.id)
        self.assertFalse(r["ok"])
        self.assertIn("DEPENDENTE", r["erro"])
        self.env["gz.clinica.adesao"].sudo().create({
            "cpf": "39053344705", "tipo": "cadastro", "convenio_id": self.coop.id,
            "estado": "aguardando_assinatura"})
        # Pedido em andamento (10/10/2026): não trava mais o CPF — a página
        # mostra a situação (sem dados pessoais) e oferece alterar o pedido.
        r = self._rpc("/adesao/api/identificar", cpf=CPF_NOVO, convenio_id=self.coop.id)
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["em_curso"])
        self.assertEqual(r["pedido"]["estado"], "aguardando_assinatura")
        self.assertNotIn("nomes", r["pedido"], "antes do código, nenhum dado do pedido")

    # ── Auditoria de 02/10/2026: cada teste falha contra o código antigo ──
    def test_troca_de_celular_nao_revela_os_dados_do_titular(self):
        self.env["res.partner"].create({"name": "Téo Souza Lima", "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO})
        r = self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=self.coop.id)
        self._rpc("/adesao/api/celular", email="titular.fw2@example.com", celular="(48) 98888-2222")
        info = self._rpc("/adesao/api/codigo", codigo=self._codigo())
        self.assertTrue(info["ok"], info)
        texto = json.dumps(info)
        self.assertNotIn("Marina", texto, "quem só provou o número novo não vê o nome")
        self.assertEqual(info["dependentes"], [])
        self.assertFalse(info["dados"]["email"])
        self.assertTrue(r["encontrado"])

    def test_sim_depois_de_nao_volta_ao_celular_do_cadastro(self):
        self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=self.coop.id)
        self._rpc("/adesao/api/celular", email="titular.fw2@example.com", celular="(48) 98888-3333")
        self._rpc("/adesao/api/celular", email="titular.fw2@example.com")          # voltou e disse "sim, é o meu"
        self.assertIn("999887766", self.enviados[-1][0].replace("-", "").replace(" ", ""))
        adesao = self.env["gz.clinica.adesao"].sudo().search(
            [("cpf", "=", "52998224725")], order="id desc", limit=1)
        self.assertFalse(adesao.troca_celular)

    def test_paciente_existente_so_e_alterado_na_aprovacao(self):
        paciente = self.env["res.partner"].create({
            "name": "Carlos Pereira Dias", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": CPF_NOVO})
        self._ate_o_formulario()
        dados = dict(DADOS_TITULAR, foto_conta=_foto(), foto_documento=_foto(), foto_selfie=_foto())
        self._rpc("/adesao/api/titular", dados=dados)
        self.assertTrue(self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)["ok"])
        adesao = self._adesao()
        # Onda c1 (A1): sem celular no cadastro, o pedido usa só os dados digitados até a
        # aprovação; aprovado (o nome confere), passa para o paciente que já existia.
        self.assertNotEqual(adesao.titular_id, paciente, "antes da aprovação, só o digitado")
        self.assertEqual(adesao.cadastro_existente_id, paciente)
        self.assertFalse(paciente.phone, "nada gravado no cadastro real antes da conferência")
        adesao.write({"estado": "pendente", "contrato_id": False})
        simular_termo_assinado(adesao)   # Q59: aprova com o termo assinado
        adesao.action_aprovar()
        self.assertEqual(adesao.titular_id, paciente, "reaproveitou o paciente, sem duplicar")
        self.assertTrue(paciente.phone, "na aprovação, os campos vazios são completados")
        self.assertEqual(paciente.zip, "88830-000")

    def test_cpf_do_dependente_igual_ao_do_titular(self):
        self._ate_o_formulario()
        dados = dict(DADOS_TITULAR, foto_conta=_foto(), foto_documento=_foto(), foto_selfie=_foto())
        self._rpc("/adesao/api/titular", dados=dados)
        dep = {"nome": "Lia Pereira Dias", "data_nascimento": "2016-05-10", "parentesco": "filho",
               "sexo": "F", "cpf": CPF_NOVO, "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}
        r = self._rpc("/adesao/api/enviar", dependentes=[dep], aceite=True)
        self.assertFalse(r["ok"])
        self.assertIn("mesmo do titular", r["erro"])

    def test_segundo_envio_e_recusado(self):
        self._ate_o_formulario()
        dados = dict(DADOS_TITULAR, foto_conta=_foto(), foto_documento=_foto(), foto_selfie=_foto())
        self._rpc("/adesao/api/titular", dados=dados)
        adesao = self._adesao()
        adesao._gz_incluir([])
        from odoo.exceptions import UserError
        with self.assertRaises(UserError):
            adesao._gz_incluir([])
        self.assertEqual(self.env["res.partner"].sudo().with_context(active_test=False).search_count(
            [("vat", "=", CPF_NOVO)]), 1, "um titular só")

    def test_lembrete_do_cadastro_chega_uma_vez_e_retoma(self):
        """A retomada do cadastro vai pela FILA (AD2C: `_gz_lembrar_cadastro` saiu; quem a
        registra na hora certa é o `_cron_recuperar`, da AD2A): o mesmo fato registrado duas
        vezes sai uma vez só, ao celular confirmado, e o link volta ao MESMO cadastro."""
        self._ate_o_formulario()
        adesao = self._adesao()
        antes = len(self.enviados)
        adesao._gz_avisar("retomada_cadastro")
        adesao._gz_avisar("retomada_cadastro")
        self._rodar_fila()
        self._rodar_fila()
        # Só os deste celular: a cópia da produção traz solicitações reais
        # paradas, e a rotina (corretamente) lembra delas também.
        novos = [(f, t) for f, t in self.enviados[antes:]
                 if "991234567" in "".join(c for c in (f or "") if c.isdigit())]
        self.assertEqual(len(novos), 1, "um lembrete só")
        fone, texto = novos[0]
        self.assertIn("991234567", fone.replace("-", "").replace(" ", ""), "ao celular CONFIRMADO")
        self.assertIn("concluir o seu cadastro", texto)
        self.assertTrue(texto.endswith(RODAPE_CAPTACAO), "captação: com a linha de SAIR")
        caminho = "/adesao/r/" + texto.split("/adesao/r/")[1].split()[0]
        self.url_open("/web/session/logout")       # outra sessão, como no celular
        r = self.url_open(caminho, allow_redirects=False, headers=NAVEGADOR)
        self.assertTrue(r.headers.get("Location", "").endswith("/adesao"))
        opcoes = self._rpc("/adesao/api/opcoes", pagina="/adesao")
        self.assertTrue(opcoes["sessao"]["cadastro"], "voltou ao MESMO cadastro")
        self.url_open("/web/session/logout")
        de_novo = self.url_open(caminho, allow_redirects=False, headers=NAVEGADOR)
        self.assertIn("convite=invalido", de_novo.headers.get("Location", ""), "uso único")

    def test_lembrete_da_inclusao_vai_ao_celular_confirmado(self):
        self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=self.coop.id)
        self._rpc("/adesao/api/celular", email="titular.fw2@example.com", celular="(48) 98888-4444")
        self._rpc("/adesao/api/codigo", codigo=self._codigo())
        adesao = self.env["gz.clinica.adesao"].sudo().search(
            [("cpf", "=", "52998224725")], order="id desc", limit=1)
        adesao.write({"identificada_em": fields.Datetime.now() - timedelta(hours=1)})
        antes = len(self.enviados)
        self.env["gz.clinica.adesao"]._cron_recuperar()
        self._rodar_fila()                        # onda a2: a retomada sai pela fila
        destinos = [re.sub(r"\D", "", f or "") for f, _t in self.enviados[antes:]]
        self.assertTrue(any("988884444" in d for d in destinos), "ao celular CONFIRMADO")
        self.assertFalse(any("999887766" in d for d in destinos), "e não ao antigo do cadastro")

    def test_termo_vai_ao_celular_confirmado_e_nao_ao_antigo(self):
        """O paciente antigo tem celular desatualizado; o termo vai ao celular
        CONFIRMADO por código, e o cadastro dele não muda antes da conferência."""
        paciente = self.env["res.partner"].create({
            "name": "Carlos Pereira Dias", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": CPF_NOVO,
            "phone": "+55 48 97777-0000"})
        self._ate_o_formulario(encontrado=True)   # "não tenho mais": confirma (48) 99123-4567
        dados = dict(DADOS_TITULAR, foto_conta=_foto(), foto_documento=_foto(), foto_selfie=_foto())
        self._rpc("/adesao/api/titular", dados=dados)
        self.assertTrue(self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)["ok"])
        adesao = self._adesao()
        contrato = adesao.contrato_id
        if not contrato:
            self.skipTest("termo de adesão não configurado nesta base")
        parte = contrato.parte_ids.filtered(lambda p: p.papel == "contratante")
        self.assertIn("991234567", (parte.telefone or "").replace("-", "").replace(" ", ""),
                      "o termo vai ao celular confirmado")
        if contrato.request_id:
            # Onda c1 (A1): outro celular → o termo é do contato com os dados digitados.
            assinante = contrato.request_id.signatario_ids.filtered(
                lambda s: s.partner_id == adesao.titular_id)
            self.assertIn("991234567", (assinante.telefone or "").replace("-", "").replace(" ", ""))
        self.assertEqual(paciente.phone, "+55 48 97777-0000", "o cadastro não muda antes da conferência")

    def test_aprovacao_atualiza_o_celular_do_cadastro(self):
        paciente = self.env["res.partner"].create({
            "name": "Carlos Pereira Dias", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": CPF_NOVO,
            "phone": "+55 48 97777-0000"})
        self._ate_o_formulario(encontrado=True)   # "não tenho mais esse número"
        dados = dict(DADOS_TITULAR, foto_conta=_foto(), foto_documento=_foto(), foto_selfie=_foto())
        self._rpc("/adesao/api/titular", dados=dados)
        self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)
        adesao = self._adesao()
        adesao.write({"estado": "pendente", "contrato_id": False})
        simular_termo_assinado(adesao)   # Q59: aprova com o termo assinado
        adesao.action_aprovar()
        self.assertIn("991234567", paciente.phone.replace("-", "").replace(" ", ""),
                      "na aprovação, o celular confirmado vira o do cadastro")

    def test_recomecar_esquece_a_solicitacao_neste_navegador(self):
        """Computador compartilhado: depois de "Recomeçar", o próximo não cai
        no cadastro de outra pessoa — mas a solicitação continua existindo
        (o dono segue pelo link do WhatsApp)."""
        self._ate_o_formulario()
        adesao = self._adesao()
        self.assertTrue(self._rpc("/adesao/api/opcoes", pagina="/adesao").get("sessao"))
        self.assertTrue(self._rpc("/adesao/api/reiniciar")["ok"])
        self.assertFalse(self._rpc("/adesao/api/opcoes", pagina="/adesao").get("sessao"),
                         "este navegador esqueceu")
        r = self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR))
        self.assertFalse(r["ok"], "sem a sessão, nada se grava")
        self.assertEqual(adesao.estado, "identificada", "a solicitação não foi cancelada")

    # ── Rodada de 02/10/2026: etapas, documentos, recepção e CRM ──────
    def test_salva_cada_etapa_e_retoma_onde_parou(self):
        self._ate_o_formulario()
        self._rpc("/adesao/api/titular_parcial", dados={"nome": "Carlos Pereira Dias",
                                                        "nascimento": "1985-04-12", "sexo": "M"})
        adesao = self._adesao()
        salvos = adesao._gz_dados_salvos()
        self.assertEqual(salvos["dados"]["nome"], "Carlos Pereira Dias")
        self.assertEqual(salvos["etapa"], 1, "volta no endereço")
        self._rpc("/adesao/api/titular_parcial", dados={"foto_conta": _foto()})
        self.assertTrue(adesao._gz_dados_salvos()["fotos"]["foto_conta"], "a foto salva na hora")

    def test_documentos_depois_e_aprovacao_so_com_eles(self):
        from odoo.exceptions import UserError
        self._ate_o_formulario()
        r = self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR), documentos_depois=True)
        self.assertTrue(r["ok"], r)
        self.assertTrue(self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)["ok"])
        adesao = self._adesao()
        self.assertTrue(adesao.documentos_pendentes)
        adesao.write({"estado": "pendente", "contrato_id": False})
        simular_termo_assinado(adesao)   # Q59: aprova com o termo assinado
        with self.assertRaisesRegex(UserError, "faltam documentos"):
            adesao.action_aprovar()

    def test_pedir_documento_e_enviar_pelo_link(self):
        self.unidade.gz_adesao_pedir_selfie = True     # FM2: a selfie só com a chave da unidade
        self._ate_o_formulario()
        self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR), documentos_depois=True)
        self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)
        adesao = self._adesao()
        assistente = self.env["gz.clinica.adesao.pedir.documento"].with_context(
            active_id=adesao.id).create({"observacao": "A foto da conta de luz está cortada."})
        self.assertTrue(assistente.conta and assistente.documento and assistente.selfie,
                        "já vêm marcados os que faltam")
        assistente.action_enviar()
        self._rodar_fila()                        # onda a2: o pedido de documento sai pela fila
        texto = self._textos("/adesao/documentos/")[-1]
        self.assertIn("cortada", texto)
        caminho = "/adesao/documentos/" + texto.split("/adesao/documentos/")[1].split()[0]
        pagina = self.url_open(caminho, headers=NAVEGADOR)
        self.assertIn("Envie os documentos", pagina.text)
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', pagina.text).group(1)
        jpeg = base64.b64decode(_foto().split(",", 1)[1])
        resposta = self.url_open(caminho, data={"csrf_token": csrf}, headers=NAVEGADOR, files={
            "foto_conta": ("c.jpg", jpeg, "image/jpeg"), "foto_documento": ("d.jpg", jpeg, "image/jpeg"),
            "foto_selfie": ("s.jpg", jpeg, "image/jpeg")})
        self.assertIn("Recebemos os seus documentos", resposta.text)
        adesao.invalidate_recordset()
        self.assertFalse(adesao.documentos_pendentes)
        self.assertTrue(adesao.foto_conta and adesao.foto_documento and adesao.foto_selfie)

    def test_recusar_com_motivo_avisa_a_pessoa(self):
        self._ate_o_formulario()
        self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR, foto_conta=_foto(),
                                                     foto_documento=_foto(), foto_selfie=_foto()))
        self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)
        adesao = self._adesao()
        self.env["gz.clinica.adesao.recusar"].with_context(active_id=adesao.id).create(
            {"motivo": "O documento enviado não confere com o CPF informado."}).action_recusar()
        self.assertEqual(adesao.estado, "cancelada")
        self._rodar_fila()                        # onda a2: a recusa sai pela fila
        self.assertTrue(self._textos("não confere com o CPF"), "o motivo vai para a pessoa")

    def test_crm_acompanha_cada_passo(self):
        self._ate_o_formulario()
        adesao = self._adesao()
        lead = adesao.lead_id
        self.assertTrue(lead, "o lead nasce quando o celular é confirmado")
        self.assertEqual(lead.stage_id, self.env.ref("gz_clinica_adesao.crm_estagio_celular"))
        self._rpc("/adesao/api/titular_parcial", dados={"nome": "Carlos Pereira Dias"})
        self.assertEqual(lead.stage_id, self.env.ref("gz_clinica_adesao.crm_estagio_dados"))
        self.assertEqual(lead.contact_name, "Carlos Pereira Dias")
        self.assertFalse(lead.partner_id, "antes da aprovação, o lead não se liga a contato nenhum")
        self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR, foto_conta=_foto(),
                                                     foto_documento=_foto(), foto_selfie=_foto()))
        self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)
        self.assertIn(lead.stage_id, self.env.ref("crm.stage_lead3") | self.env.ref(
            "gz_clinica_adesao.crm_estagio_conferencia"))
        adesao.action_cancelar()
        self.assertFalse(lead.active, "cancelada: o lead sai do quadro")
        self.assertTrue(self.env.ref("crm.stage_lead1").exists(), "o Novo Lead fica intocado")

    def test_alerta_de_possivel_duplicidade(self):
        self.env["res.partner"].create({"name": "Carlos Pereira Dias", "vat": "111.444.777-35",
                                        "data_nascimento": "1985-04-12"})
        self._ate_o_formulario()
        self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR, foto_conta=_foto(),
                                                     foto_documento=_foto(), foto_selfie=_foto()))
        self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)
        self.assertIn("Possível duplicidade", self._adesao().alertas)

    def test_suporte_configuravel(self):
        empresa = self.coop.convenio_company_id or self.env.company
        empresa.gz_adesao_whatsapp_suporte = "48 99777-1234"
        self.assertIn("5548997771234", empresa._gz_adesao_link_suporte())

    def test_suporte_configurado_numa_unidade_vale_para_todas(self):
        """02/10/2026: o número posto na GPR não valia na FOR, e a página
        usava o telefone fixo de cadastro da FOR."""
        Empresa = self.env["res.company"].sudo()
        Empresa.search([]).write({"gz_adesao_whatsapp_suporte": False})
        outra = Empresa.create({"name": "Unidade sem número", "phone": "(48) 3055-4004"})
        configurada = Empresa.create({"name": "Unidade configurada",
                                      "gz_adesao_whatsapp_suporte": "48 99952-9503"})
        self.assertIn("5548999529503", outra._gz_adesao_link_suporte(),
                      "vale o número de outra unidade, e não o fixo")
        self.assertIn("5548999529503", configurada._gz_adesao_link_suporte())

    # ── Limites contra abuso (02/10/2026) ─────────────────────────────
    def test_janela_conta_so_cpfs_diferentes_e_zera_com_o_tempo(self):
        from odoo.addons.gz_clinica_adesao.controllers.main import janela_cpfs
        tentados, agora = {}, 1000000.0
        for _i in range(10):                       # o MESMO CPF, dez vezes
            ok, tentados, _m = janela_cpfs(tentados, "11111111111", agora, 2)
            self.assertTrue(ok, "repetir o próprio CPF não consome tentativa")
        ok, tentados, _m = janela_cpfs(tentados, "22222222222", agora + 10, 2)
        self.assertTrue(ok)
        ok, tentados, minutos = janela_cpfs(tentados, "33333333333", agora + 20, 2)
        self.assertFalse(ok, "o terceiro CPF diferente passa do limite de 2")
        self.assertEqual(minutos, 60, "diz em quanto tempo libera")
        ok, _t, _m = janela_cpfs(tentados, "33333333333", agora + 3601, 2)
        self.assertTrue(ok, "depois de uma hora, o contador zerou")

    def test_limite_por_aparelho_configuravel(self):
        self.env["ir.config_parameter"].sudo().set_param("gz_adesao.limite_sessao_hora", "2")
        cpfs = ["390.533.447-05", "111.444.777-35", "529.982.247-25"]
        for cpf in cpfs[:2]:
            r = self._rpc("/adesao/api/identificar", cpf=cpf, convenio_id=self.coop.id)
            self.assertNotIn("CPFs diferentes", r.get("erro") or "")
        r = self._rpc("/adesao/api/identificar", cpf=cpfs[2], convenio_id=self.coop.id)
        self.assertFalse(r["ok"])
        self.assertIn("Tente de novo em", r["erro"])
        r = self._rpc("/adesao/api/identificar", cpf=cpfs[0], convenio_id=self.coop.id)
        self.assertNotIn("CPFs diferentes", r.get("erro") or "", "um CPF já tentado continua livre")

    # ── O termo assinado, por e-mail à unidade (03/10/2026) ───────────
    def _assinado_pronto(self):
        self._ate_o_formulario()
        self._rpc("/adesao/api/titular", dados=dict(DADOS_TITULAR, foto_conta=_foto(),
                                                     foto_documento=_foto(), foto_selfie=_foto()))
        self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)
        adesao = self._adesao()
        adesao.write({"estado": "aguardando_assinatura"})
        return adesao, adesao._gz_empresa()

    def _configurar(self, empresa, **momentos):
        destino = self.env["res.partner"].create({"name": "Arquivo da unidade",
                                                  "email": "arquivo.unidade@example.com"})
        valores = {"gz_adesao_email_ids": [(6, 0, destino.ids)], "gz_adesao_m_enviada": False,
                   "gz_adesao_m_assinado": False, "gz_adesao_m_atrasada": False}
        valores.update({"gz_adesao_m_%s" % m: v for m, v in momentos.items()})
        empresa.write(valores)
        return destino

    def _emails_para(self, destino):
        return self.env["mail.mail"].sudo().search([("email_to", "ilike", destino.email)])

    def test_termo_assinado_vai_por_email_uma_vez(self):
        """Avisar por e-mail (03/10/2026): o momento "termo assinado", por
        TEMPLATE, com o PDF e o layout da marca — e uma vez só."""
        adesao, empresa = self._assinado_pronto()
        destino = self._configurar(empresa, assinado=True, enviada=True)
        pdf = base64.b64encode(b"%PDF-1.4 termo assinado")
        with patch.object(type(adesao), "_gz_termo_assinado_pdf", return_value=(pdf, "Termo.pdf")):
            adesao._gz_termo_assinado()
            adesao.write({"estado": "aguardando_assinatura"})
            adesao._gz_termo_assinado()           # o evento repetido
        emails = self._emails_para(destino)
        self.assertEqual(len(emails), 1, "um só: o 'termo assinado' substitui o 'pedido enviado'")
        self.assertEqual(emails.attachment_ids.mapped("name"), ["Termo.pdf"])
        self.assertIn("Termo assinado", emails.subject)
        self.assertIn("CONVSUL", emails.body_html, "vestido pelo layout da marca")
        self.assertIn("aviso interno", emails.body_html)

    def test_assinado_desligado_cai_no_pedido_enviado_sem_pdf(self):
        adesao, empresa = self._assinado_pronto()
        destino = self._configurar(empresa, enviada=True)
        adesao._gz_termo_assinado()
        emails = self._emails_para(destino)
        self.assertEqual(len(emails), 1)
        self.assertFalse(emails.attachment_ids)

    def test_tudo_desligado_nao_envia(self):
        adesao, empresa = self._assinado_pronto()
        destino = self._configurar(empresa)
        adesao._gz_termo_assinado()
        self.assertFalse(self._emails_para(destino))

    def test_destinatarios_proprios_do_momento(self):
        adesao, empresa = self._assinado_pronto()
        padrao = self._configurar(empresa, assinado=True)
        proprio = self.env["res.partner"].create({"name": "Coordenação",
                                                  "email": "coordenacao@example.com"})
        empresa.gz_adesao_m_assinado_ids = [(6, 0, proprio.ids)]
        adesao._gz_termo_assinado()
        self.assertTrue(self._emails_para(proprio))
        self.assertFalse(self._emails_para(padrao), "com lista própria, a padrão não recebe")

    def test_sem_destinatarios_nao_trava(self):
        adesao, empresa = self._assinado_pronto()
        empresa.write({"gz_adesao_email_ids": [(5, 0, 0)], "gz_adesao_m_assinado": True,
                       "gz_adesao_m_assinado_ids": [(5, 0, 0)]})
        adesao._gz_termo_assinado()
        self.assertEqual(adesao.estado, "pendente", "a assinatura seguiu normalmente")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ad2c")
class TestCadastroAD2C(_Pagina, HttpCase):
    """Testes da tarefa AD2C (decisao_admin §3: Selfie, F4, F7, A12; convite da ficha, §4.4).

    Vermelhos contra `adesao_w1`: a selfie ia para o `image_1920` do titular (cadastro.py:322) e
    a migração não existia; cada link de documentos novo matava o anterior (um `docs_hash` só);
    documento recebido não avisava ninguém nem recomeçava o prazo; o lead nascia sem vendedor; o
    convite da ficha usava o texto antigo da empresa, sem a linha de SAIR."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.outra = self.env["res.company"].create({"name": "Unidade Vizinha AD2C",
                                                     "phone": "(48) 3535-0000"})
        self.outra.partner_id.tz = FUSO
        # FM2 (2110a): a selfie só com a chave "Pedir selfie" da unidade (padrão desligada); estes
        # testes dos links de documentos a pedem.
        self.unidade.gz_adesao_pedir_selfie = True

    def _usuario(self, login, empresa):
        return new_test_user(self.env, login=login, groups="base.group_user",
                             company_id=empresa.id, company_ids=[(6, 0, empresa.ids)])

    def _pedido_cadastro(self, estado="pendente", **valores):
        return self.env["gz.clinica.adesao"].sudo().create(dict({
            "tipo": "cadastro", "estado": estado, "cpf": "39053344705",
            "convenio_id": self.coop.id, "company_id": self.unidade.id,
            "t_nome": "Carlos Pereira Dias", "documentos_pendentes": True}, **valores))

    @staticmethod
    def _token(link):
        return link.rstrip("/").rsplit("/", 1)[1]

    def _mandar_pela_pagina(self, adesao, token, **fotos):
        caminho = "/adesao/documentos/%s/%s" % (adesao.id, token)
        pagina = self.url_open(caminho, headers=NAVEGADOR)
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', pagina.text)
        self.assertTrue(csrf, "o link abre o formulário de envio")
        jpeg = base64.b64decode(_foto().split(",", 1)[1])
        arquivos = {campo: ("%s.jpg" % campo, jpeg, "image/jpeg") for campo in fotos}
        return self.url_open(caminho, data={"csrf_token": csrf.group(1)}, files=arquivos,
                             headers=NAVEGADOR)

    # ── Selfie (LGPD R3): só serve à conferência ────────────────────────
    def test_selfie_nao_vira_foto_do_contato(self):
        self._ate_o_formulario()
        dados = dict(DADOS_TITULAR, foto_conta=_foto(), foto_documento=_foto(), foto_selfie=_foto())
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dados)["ok"])
        self.assertTrue(self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)["ok"])
        adesao = self._adesao()
        titular = adesao.titular_id
        self.assertTrue(adesao.titular_criado)
        self.assertTrue(adesao.foto_selfie, "a selfie fica no pedido, para a conferência")
        self.assertFalse(titular.image_1920, "a selfie nunca vira a foto do contato")
        self.assertFalse(self.env["ir.attachment"].sudo().search_count([
            ("res_model", "=", "res.partner"), ("res_id", "=", titular.id),
            ("res_field", "=", "image_1920")]))
        adesao.write({"estado": "pendente", "contrato_id": False})
        simular_termo_assinado(adesao)   # Q59: aprova com o termo assinado
        adesao.action_aprovar()
        self.assertTrue(titular.is_paciente)
        self.assertFalse(titular.image_1920, "nem na aprovação")

    def test_migracao_tira_selfie_do_contato(self):
        selfie = _foto().split(",", 1)[1]
        propria = _foto(cor=(10, 90, 160)).split(",", 1)[1]
        Partner = self.env["res.partner"].sudo()
        virou = Partner.create({"name": "Contato Com A Selfie", "image_1920": selfie})
        arquivado = Partner.create({"name": "Contato Recusado", "image_1920": selfie,
                                    "active": False})
        com_foto = Partner.create({"name": "Contato Com Foto Própria", "image_1920": propria})
        pedidos = self._pedido_cadastro("concluida", titular_id=virou.id, titular_criado=True,
                                        foto_selfie=selfie) \
            | self._pedido_cadastro("cancelada", titular_id=arquivado.id, titular_criado=True,
                                    foto_selfie=selfie) \
            | self._pedido_cadastro("pendente", titular_id=com_foto.id, foto_selfie=selfie)
        self.assertTrue(virou.image_1920, "o banco de antes da versão: a selfie no contato")
        migracao = _migracao_selfie()
        migracao.migrate(self.env.cr, "19.0.5.7.0")
        self.env.invalidate_all()
        self.assertFalse(virou.image_1920, "a selfie saiu do contato")
        self.assertFalse(arquivado.image_1920, "também do contato arquivado")
        self.assertFalse(self.env["ir.attachment"].sudo().search_count([
            ("res_model", "=", "res.partner"), ("res_id", "in", (virou | arquivado).ids),
            ("res_field", "in", ("image_1920", "image_1024", "image_512", "image_256",
                                 "image_128"))]), "e as cópias reduzidas também")
        self.assertTrue(com_foto.image_1920, "foto que não é a selfie fica")
        self.assertTrue(all(pedidos.mapped("foto_selfie")), "no pedido, a selfie continua")
        migracao.migrate(self.env.cr, "19.0.5.7.0")           # idempotente
        migracao.migrate(self.env.cr, None)                   # instalação nova: nada a fazer
        self.env.invalidate_all()
        self.assertTrue(com_foto.image_1920)
        self.assertFalse(virou.image_1920)

    # ── F7: vários links de documentos ──────────────────────────────────
    def test_varios_links_de_documentos_valem(self):
        adesao = self._pedido_cadastro()
        ok = adesao._gz_docs_token_ok
        adesao.write({"docs_hash": adesao._gz_hash("docs:legado-ad2c"),
                      "docs_expira": fields.Datetime.now() + timedelta(days=2)})
        self.assertTrue(ok("legado-ad2c"), "o link de antes da versão vale")
        agora = fields.Datetime.now()
        with freeze_time(agora - timedelta(days=5)):
            primeiro = self._token(adesao._gz_link_documentos(["foto_conta"]))
        segundo = self._token(adesao._gz_link_documentos(["foto_conta", "foto_selfie"]))
        self.assertTrue(ok(primeiro), "o link anterior continua valendo")
        self.assertTrue(ok(segundo))
        self.assertTrue(ok("legado-ad2c"), "o legado vale até vencer")
        self.assertFalse(ok("outro-token"))
        self.env.cr.execute("SELECT row_to_json(a)::text FROM gz_clinica_adesao a WHERE id = %s",
                            (adesao.id,))
        linha = self.env.cr.fetchone()[0]
        self.assertFalse(primeiro in linha or segundo in linha, "no pedido, só as impressões")
        with freeze_time(agora + timedelta(days=3)):
            self.assertFalse(ok(primeiro), "7 dias cada um: o primeiro venceu")
            self.assertFalse(ok("legado-ad2c"))
            self.assertTrue(ok(segundo))
        # Os dois abrem a página; o que chega por um vale para o pedido.
        self._mandar_pela_pagina(adesao, primeiro, foto_conta=True)
        adesao.invalidate_recordset()
        self.assertTrue(adesao.foto_conta)
        self.assertEqual(adesao.docs_pedidos, "foto_selfie", "falta o que o último pedido pediu")
        self.assertTrue(ok(segundo), "recebeu parte: os links seguem valendo")
        self._mandar_pela_pagina(adesao, segundo, foto_selfie=True)
        adesao.invalidate_recordset()
        self.assertTrue(adesao.foto_conta and adesao.foto_selfie)
        self.assertFalse(ok(primeiro) or ok(segundo), "recebeu tudo: nenhum link sobra")
        # No máximo 10 ao mesmo tempo: o mais antigo sai.
        outro = self._pedido_cadastro(cpf="11144477735")
        tokens = [self._token(outro._gz_link_documentos(["foto_documento"])) for _i in range(11)]
        self.assertFalse(outro._gz_docs_token_ok(tokens[0]))
        self.assertTrue(all(outro._gz_docs_token_ok(t) for t in tokens[1:]))
        outro.write({"estado": "cancelada"})
        self.assertFalse(outro._gz_docs_token_ok(tokens[-1]), "pedido encerrado: nenhum vale")

    # ── F4: documento recebido avisa e recomeça o prazo ─────────────────
    def test_documento_recebido_reinicia_prazo_e_avisa(self):
        resp = self._usuario("ad2c_resp", self.unidade)
        vizinho = self._usuario("ad2c_resp_vizinho", self.outra)
        self.unidade.write({"gz_adesao_responsavel_ids": [(6, 0, resp.ids)],
                            "gz_adesao_prazo_horas": 4.0, "gz_adesao_horario_comercial": False})
        self.outra.gz_adesao_responsavel_ids = [(6, 0, vizinho.ids)]
        agora = fields.Datetime.now()
        adesao = self._pedido_cadastro(prazo_em=agora - timedelta(hours=3), atrasada=True,
                                       escalada_em=agora - timedelta(hours=1))
        token = self._token(adesao._gz_link_documentos(["foto_conta", "foto_documento"]))
        self._mandar_pela_pagina(adesao, token, foto_conta=True)
        adesao.invalidate_recordset()
        self.assertTrue(adesao.foto_conta)
        self.assertFalse(adesao.atrasada, "o prazo recomeçou: não está mais atrasada")
        self.assertFalse(adesao.escalada_em, "o novo prazo também é vigiado")
        self.assertGreaterEqual(adesao.prazo_em, agora + timedelta(hours=4) - timedelta(minutes=1),
                                "prazo da unidade contado a partir da chegada")
        self.assertLessEqual(adesao.prazo_em, fields.Datetime.now() + timedelta(hours=4))
        mensagem = self.env["mail.message"].sudo().search([
            ("model", "=", "gz.clinica.adesao"), ("res_id", "=", adesao.id),
            ("body", "ilike", "Documentos recebidos")], order="id desc", limit=1)
        self.assertTrue(mensagem)
        self.assertIn("conta de luz", mensagem.body)
        self.assertIn(resp.partner_id, mensagem.partner_ids, "os responsáveis são notificados")
        self.assertNotIn(vizinho.partner_id, mensagem.partner_ids, "e só os da unidade do pedido")
        self.assertTrue(self.env["mail.notification"].sudo().search_count([
            ("mail_message_id", "=", mensagem.id), ("res_partner_id", "=", resp.partner_id.id)]))
        atividade = adesao.activity_ids.filtered(lambda a: a.user_id == resp)
        self.assertEqual(len(atividade), 1, "a conferência tem dono")
        self.assertEqual(atividade.date_deadline, fields.Date.to_date(
            adesao._gz_hora_local(adesao.prazo_em, "%Y-%m-%d")), "o prazo novo, no dia local")
        # Ainda falta o documento: o mesmo link segue valendo.
        self.assertTrue(adesao._gz_docs_token_ok(token))
        # Antes da assinatura não há prazo correndo: só o aviso.
        assinando = self._pedido_cadastro("aguardando_assinatura", cpf="11144477735")
        token = self._token(assinando._gz_link_documentos(["foto_selfie"]))
        self._mandar_pela_pagina(assinando, token, foto_selfie=True)
        assinando.invalidate_recordset()
        self.assertFalse(assinando.prazo_em)
        self.assertTrue(assinando.message_ids.filtered(
            lambda m: "Documentos recebidos" in (m.body or "") and resp.partner_id in m.partner_ids))

    # ── Convite da ficha: o texto do momento "convite" da unidade ───────
    def test_convite_com_texto_da_unidade_e_linha_de_sair(self):
        Mensagem = self.env["gz.clinica.adesao.mensagem"].sudo()
        (self.unidade | self.outra)._gz_adesao_mensagens_garantir()

        def convite(empresa):
            return Mensagem.search([("company_id", "=", empresa.id), ("momento", "=", "convite")])

        self.unidade.gz_adesao_nome_unidade = "Convsul Unidade AD2C"
        convite(self.unidade).texto_whatsapp = ("{nome}, a {unidade} convida: inclua a família "
                                                "no {convenio} {pedido}por {valor_dependente}: "
                                                "{link_dependentes}")
        convite(self.outra).texto_whatsapp = "TEXTO DA VIZINHA {link_dependentes}"
        contato_de_teste(self.titular, phone="+55 48 97777-5555")
        r = self.titular.action_gz_enviar_link_inclusao()
        self.assertEqual(r["params"]["type"], "success")
        [chamada] = [c for c in self.chamadas if c["source"] == "gz_clinica_adesao_convite"]
        texto = chamada["texto"]
        self.assertRegex(texto, r"^Marina, a Convsul Unidade AD2C convida: inclua a família no "
                                r"Coop Auto por R\$ 18,00: \S+/adesao/k/\S+\n\n")
        self.assertTrue(texto.endswith("\n\n" + RODAPE_CAPTACAO), "captação: a linha de SAIR")
        self.assertNotIn(RODAPE_PROCESSO, texto)
        self.assertNotIn("VIZINHA", texto, "o texto da unidade do convênio, nunca o de outra")
        self.assertNotIn("{", texto, "sem pedido, as variáveis do pedido ficam vazias")
        self.assertEqual(chamada.get("finalidade", "geral"), "geral", "convite respeita o SAIR")
        convite(self.unidade).ativo = False
        with self.assertRaisesRegex(UserError, "desligado"):
            self.titular.action_gz_enviar_link_inclusao()

    # ── A12: o lead com o vendedor da unidade ───────────────────────────
    def test_lead_com_vendedor_da_unidade(self):
        vendedor = self._usuario("ad2c_vendedor", self.unidade)
        vizinho = self._usuario("ad2c_vendedor_vizinho", self.outra)
        self.unidade.gz_adesao_crm_user_id = vendedor
        self.outra.gz_adesao_crm_user_id = vizinho
        self._ate_o_formulario()
        lead = self._adesao().lead_id
        self.assertTrue(lead, "o lead nasce quando o celular é confirmado")
        self.assertEqual(lead.user_id, vendedor, "o vendedor da unidade do pedido")
        # Vendedor que não entra na unidade: o lead nasce sem vendedor (o funil não para).
        self.unidade.gz_adesao_crm_user_id = vizinho
        pedido = self._pedido_cadastro("identificada", cpf="11144477735")
        pedido._gz_crm_sincronizar()
        self.assertTrue(pedido.lead_id)
        self.assertFalse(pedido.lead_id.user_id)
        # Sem vendedor configurado: como antes.
        self.unidade.gz_adesao_crm_user_id = False
        sem = self._pedido_cadastro("identificada", cpf="52998224725")
        sem._gz_crm_sincronizar()
        self.assertTrue(sem.lead_id)
        self.assertFalse(sem.lead_id.user_id)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_inta2")
class TestCrmConcorrencia(TransactionCase, _Base):
    """Integração da onda a2 (INTA2, 16/10/2026), achado do roteiro do navegador: duas fotos do
    cadastro escolhidas em seguida salvam em duas requisições (`titular_parcial`) no mesmo pedido.
    O conflito de concorrência na gravação do PEDIDO acontecia no savepoint do CRM, dentro do
    `except` dele: era engolido, a transação ficava abortada e a requisição caía com erro 500, em
    vez de o Odoo repeti-la (`odoo.service.model.retrying`)."""

    def test_conflito_de_concorrencia_do_pedido_sobe_para_o_odoo_repetir(self):
        _titular, vinculo = self._cenario(self.env)
        adesao = self.env["gz.clinica.adesao"].sudo().create({
            "tipo": "cadastro", "estado": "identificada", "cpf": "39053344705",
            "convenio_id": vinculo.convenio_id.id,
            "company_id": vinculo.convenio_id.convenio_company_id.id, "celular": "48991234567"})
        self.env.flush_all()
        original = Environment.flush_all
        conflito = {"pendente": True}

        def gravar_com_conflito(env):
            if conflito.pop("pendente", False):
                raise SerializationFailure("could not serialize access due to concurrent update")
            return original(env)

        # (o `assertRaises` do Odoo abre um savepoint, que grava: o conflito só vale depois dele)
        with self.assertRaises(SerializationFailure), \
                patch.object(Environment, "flush_all", gravar_com_conflito):
            adesao.write({"t_nome": "Carla Pereira Nunes"})
        self.assertFalse(conflito, "o conflito aconteceu na gravação do pedido")
        # Erro do próprio lead continua indo só ao log: o autoatendimento não cai por causa do CRM.
        with patch.object(type(adesao), "_gz_crm_aplicar", side_effect=ValueError("CRM fora")), \
                mute_logger("odoo.addons.gz_clinica_adesao.models.crm_funil"):
            adesao.write({"t_nome": "Carla Roteiro Nunes"})
        self.env.flush_all()
        self.assertEqual(adesao.t_nome, "Carla Roteiro Nunes")
