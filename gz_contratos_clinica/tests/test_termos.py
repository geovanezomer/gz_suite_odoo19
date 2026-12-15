# -*- coding: utf-8 -*-
"""Termos automáticos — pelo caminho da recepção. Rodar: --test-tags gz_termos
(empresa do termo, A3: --test-tags gz_up_ad1k)
"""
import importlib.util
import pathlib

from odoo.tests import tagged

from odoo.addons.gz_clinica.tests.comum import (
    GzClinicaTestCase, contato_de_teste, docs_da_transferencia, marca_do_servidor)
from odoo.addons.gz_clinica.tests.test_reajuste import _criar_pagina

MIGRACAO_A3 = (pathlib.Path(__file__).parents[1] / "migrations" / "19.0.2.8.0"
               / "post-10-termos-empresa.py")


def _ligar_termos(env):
    """Termos automáticos ligados, link só por e-mail, sem código."""
    icp = env["ir.config_parameter"].sudo()
    for chave, valor in (("gz_sign.codigo_exigir", False),
                         ("gz_sign.link_email", "True"),
                         ("gz_sign.link_whatsapp", False),
                         ("gz_sign.copia_conclusao", False),
                         ("gz_termos.adesao_auto", "True"),
                         ("gz_termos.inclusao_auto", "True"),
                         ("gz_termos.exclusao_auto", "False"),
                         ("gz_termos.cancelamento_auto", "True")):
        icp.set_param(chave, valor)
    # Os MODELOS de cada evento: os semeados pelo módulo. A base pode
    # ter trocado (ou apagado) a escolha nas Configurações (26/09/2026).
    for evento in ("adesao", "inclusao", "exclusao", "cancelamento"):
        modelo = env.ref(
            "gz_contratos_clinica.modelo_termo_%s" % evento,
            raise_if_not_found=False)
        if modelo:
            icp.set_param("gz_termos.%s_modelo_id" % evento,
                          str(modelo.id))


@tagged("post_install", "-at_install", "gz_termos")
class TestTermos(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Contrato = cls.env["gz.contrato"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (termos)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 36.0,
            "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano termos", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 10,
            "trocas_periodo_meses": 12, "dependentes_max": 5})

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente(
            "Titular Termos", vat="529.982.247-25", email="t@termos.test")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-TERMOS"})

    def _tipo(self, evento):
        return self.env.ref("gz_contratos_clinica.tipo_termo_%s" % evento)

    def _termos(self, evento):
        return self.Contrato.search([("tipo_id", "=", self._tipo(evento).id),
                                     ("vinculo_id", "=", self.v_tit.id)])

    def _dep(self, nome, **extra):
        pessoa = self._gz_paciente(nome)
        vals = {"paciente_id": pessoa.id, "convenio_id": self.convenio.id,
                "tipo_titularidade": "dependente",
                "titular_id": self.titular.id,
                "numero_identificacao": "UC-TERMOS"}
        vals.update(extra)
        return self.Vinculo.create(vals)

    def _enviar(self):
        self.Contrato._cron_gz_termos_enviar()

    def test_adesao_gerada_e_enviada(self):
        termo = self._termos("adesao")
        self.assertEqual(len(termo), 1)
        self._enviar()
        self.assertEqual(termo.estado, "em_assinatura")
        self.assertEqual(termo.request_id.state, "enviado")
        self.assertEqual(self.v_tit.gz_termo_situacao, "aguardando")

    def test_dois_dependentes_de_uma_vez_um_termo(self):
        self._enviar()  # a adesão já saiu: inclusão é termo próprio
        pessoas = [self._gz_paciente("Dep A"), self._gz_paciente("Dep B")]
        self.Vinculo.create([{
            "paciente_id": p.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": "UC-TERMOS"} for p in pessoas])
        termo = self._termos("inclusao")
        self.assertEqual(len(termo), 1)
        self.assertEqual(len(termo.dependente_vinculo_ids), 2)

    def test_remessa_nao_gera_termo(self):
        self.v_tit.with_context(gz_remessa=marca_do_servidor()).ativo = False
        self.assertFalse(self._termos("cancelamento"))

    def test_sem_contato_nao_trava_a_operacao(self):
        # Sem e-mail E sem telefone: com telefone o link sai por WhatsApp
        # e o termo fica "aguardando", que é o certo (26/09/2026).
        # O termo de ADESÃO do titular (criado no setUp, com o e-mail dele)
        # sai primeiro; senão o dependente entraria nele (26/09/2026).
        self._enviar()
        # Obra 0811: o contato do titular só muda pela troca provada — o arranjo do cenário grava
        # pelo caminho do servidor (`contato_de_teste`).
        contato_de_teste(self.titular, email=False, phone=False)
        if "gz_whatsapp" in self.titular._fields:
            self.titular.gz_whatsapp = False
        dep = self._dep("Sem contato")
        self.assertTrue(dep.ativo, "A inclusão acontece")
        self._enviar()
        self.assertEqual(dep.gz_termo_situacao, "sem_contato")

    def test_cpf_invalido_nao_trava_a_operacao(self):
        outro = self._gz_paciente("CPF ruim", email="c@t.test")
        outro.sudo().write({"vat": "111.111.111-11"})
        v = self.Vinculo.create({"paciente_id": outro.id,
                                 "convenio_id": self.convenio.id,
                                 "numero_identificacao": "UC-RUIM"})
        self.assertTrue(v.ativo)

    def test_inclusao_pendente_cai_se_o_dependente_sair(self):
        self._enviar()
        dep = self._dep("Sai logo")
        termo = self._termos("inclusao")
        self._enviar()
        dep.ativo = False
        self.assertEqual(termo.estado, "cancelado")

    def test_adesao_assinada_registra_aceite(self):
        self._enviar()
        termo = self._termos("adesao")
        termo.request_id.signatario_ids._gz_registrar_assinatura(aceite="T")
        self.assertEqual(termo.estado, "assinado")
        self.assertEqual(self.v_tit.aceite_estado, "aceito")
        self.assertEqual(self.v_tit.gz_termo_situacao, "assinado")

    def test_exclusao_desligada_nao_gera_ligada_gera(self):
        dep = self._dep("Excluir")
        dep.ativo = False
        self.assertFalse(self.Contrato.search([
            ("tipo_id", "=", self._tipo("exclusao").id)]))
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_termos.exclusao_auto", "True")
        dep2 = self._dep("Excluir 2")
        dep2.ativo = False
        self.assertTrue(self.Contrato.search([
            ("tipo_id", "=", self._tipo("exclusao").id),
            ("dependente_vinculo_ids", "in", dep2.ids)]))

    def test_cancelamento_um_termo_sem_exclusoes_avulsas(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_termos.exclusao_auto", "True")
        self._dep("Vai junto")
        self.v_tit.ativo = False
        self.assertEqual(len(self._termos("cancelamento")), 1)
        self.assertFalse(self.Contrato.search([
            ("tipo_id", "=", self._tipo("exclusao").id)]))

    def test_transferencia_adesao_do_novo_ja_assinada_em_papel(self):
        """O2B (D7): o novo titular assina ANTES — o termo de adesão dele nasce "assinado em
        papel" com o documento da transferência, nunca "a assinar" depois do fato."""
        dep = self._dep("Novo titular")
        self.v_tit.gz_transferir_titularidade(dep, "sai", "teste", **docs_da_transferencia())
        adesao = self.Contrato.search([
            ("tipo_id", "=", self._tipo("adesao").id), ("vinculo_id", "=", dep.id)])
        self.assertEqual(len(adesao), 1)
        self.assertEqual(adesao.estado, "assinado")
        self.assertEqual(adesao.assinatura_meio, "papel")
        self.assertEqual(dep.aceite_estado, "aceito")
        self.assertFalse(self._termos("cancelamento"))
        self.assertEqual(self._termos("adesao").estado, "cancelado",
                         "O termo pendente do titular antigo perde o sentido")

    def test_desmarcar_envio_automatico_desliga(self):
        self.env["res.config.settings"].create(
            {"gz_termo_inclusao_auto": False}).execute()
        self.assertFalse(self.env["res.config.settings"].create(
            {}).gz_termo_inclusao_auto)
        self._dep("Sem termo")
        self.assertFalse(self._termos("inclusao"))

    def test_familia_nova_recebe_um_termo_so(self):
        dep = self._dep("Filho de família nova")
        self.assertFalse(self._termos("inclusao"),
                         "A adesão ainda na fila já cobre o dependente")
        adesao = self._termos("adesao")
        self.assertIn(dep, adesao.dependente_vinculo_ids)
        self.assertEqual(dep.gz_termo_situacao, "enviando")

    def test_quem_sai_antes_do_envio_sai_do_termo(self):
        dep = self._dep("Entrou e saiu")
        dep.ativo = False
        self.assertNotIn(dep, self._termos("adesao").dependente_vinculo_ids)

    def test_inclusao_pelo_portal_nao_faz_do_titular_o_responsavel(self):
        portal = self.env["res.users"].create({
            "name": "Titular portal", "login": "titular_portal_termos",
            "group_ids": [(6, 0, [self.env.ref("base.group_portal").id])]})
        self._enviar()
        pessoa = self._gz_paciente("Pelo portal")
        self.Vinculo.with_user(portal).sudo().create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": "UC-TERMOS"})
        self._enviar()
        pedido = self._termos("inclusao").request_id
        self.assertTrue(pedido)
        self.assertNotEqual(pedido.responsavel_id, portal)

    def test_termo_em_papel_so_oferece_o_papel(self):
        acao = self.v_tit.action_gz_registrar_aceite()
        self.assertEqual(acao["context"]["default_metodo"], "presencial")
        self.assertTrue(acao["context"]["gz_so_papel"])

    def test_adesao_registra_a_versao_dos_termos(self):
        pagina = _criar_pagina(self.env, "/termos-adesao", "termos")
        pagina.gz_publicar_revisao("Primeira versão")
        pagina.gz_publicar_revisao("Segunda")
        termo = self._termos("adesao")
        termo.action_gerar_documento()
        self.assertIn("versão 2", str(termo.corpo_renderizado))

    def test_assunto_amigavel_para_o_associado(self):
        self._enviar()
        pedido = self._termos("adesao").request_id
        self.assertEqual(pedido.assunto,
                         "Termo de adesão — Cooperativa (termos)")

    def test_reenviar_pela_janela(self):
        self._enviar()
        antes = self._termos("adesao").request_id.signatario_ids.token_hash
        self.v_tit.action_gz_termo_reenviar()
        depois = self._termos("adesao").request_id.signatario_ids.token_hash
        self.assertNotEqual(antes, depois)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t5")
class TestFamiliaUnicaTermos(GzClinicaTestCase):
    """O anexo "grupo familiar" lê a família pela primitiva única (T5,
    12/10/2026). Mesmo resultado de antes (passa na onda0 e depois): os
    dependentes ATIVOS desta UC, do mais novo para o mais antigo — nem
    quem saiu, nem quem aguarda aprovação, nem a família do mesmo titular
    em outro convênio."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor()))
        Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.coop = cls.env["res.partner"].create({
            "name": "Cooperativa (anexo T5)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        outro = cls.env["res.partner"].create({
            "name": "Outro convênio (anexo T5)", "is_company": True, "is_convenio": True})
        titular = cls._gz_paciente("Titular Anexo (T5)", vat="529.982.247-25")
        cls.v_tit = Vinculo.create({"paciente_id": titular.id, "convenio_id": cls.coop.id,
                                    "numero_identificacao": "UC-ANEXO"})
        Vinculo.create({"paciente_id": titular.id, "convenio_id": outro.id,
                        "numero_identificacao": "CART-ANEXO"})

        def dep(nome, cpf, convenio=cls.coop, uc="UC-ANEXO"):
            pessoa = cls._gz_paciente(nome, vat=cpf)
            return Vinculo.create({
                "paciente_id": pessoa.id, "convenio_id": convenio.id,
                "tipo_titularidade": "dependente", "titular_id": titular.id,
                "numero_identificacao": uc})

        cls.primeiro = dep("Primeiro Anexo (T5)", "111.444.777-35")
        cls.segundo = dep("Segundo Anexo (T5)", "390.533.447-05")
        saiu = dep("Saiu Anexo (T5)", "153.509.460-56")
        saiu.ativo = False
        Vinculo._gz_incluir_dependentes(
            cls.v_tit, [{"nome": "Aguarda Anexo (T5)", "cpf": "276.437.648-08"}],
            origem="autoatendimento", ativo=False)
        dep("Outro Anexo (T5)", "862.375.180-96", convenio=outro, uc="CART-ANEXO")

    def test_anexo_traz_os_ativos_desta_uc(self):
        contrato = self.env["gz.contrato"].new({"vinculo_id": self.v_tit.id})
        pessoas = contrato._gz_pessoas_do_anexo()
        self.assertEqual(pessoas.ids, (self.segundo | self.primeiro).ids,
                         "Ativos desta UC, do mais novo para o mais antigo")

    def test_dependentes_do_contrato_tem_precedencia(self):
        contrato = self.env["gz.contrato"].new({
            "vinculo_id": self.v_tit.id,
            "dependente_vinculo_ids": [(6, 0, self.primeiro.ids)]})
        self.assertEqual(contrato._gz_pessoas_do_anexo()._origin, self.primeiro)


def _migracao_a3():
    """O post-10 da 19.0.2.8.0, carregado como o Odoo carrega (mesmo nome de
    módulo, para o log sair no mesmo logger da atualização real)."""
    spec = importlib.util.spec_from_file_location(
        "odoo.upgrade.gz_contratos_clinica.19.0.2.8.0.post-10-termos-empresa",
        MIGRACAO_A3)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ad1k")
class TestTermoEmpresaDoConvenio(GzClinicaTestCase):
    """A3 (15/10/2026): o termo nasce na UNIDADE DO CONVÊNIO, não na empresa
    ativa. No site, `env.company` é a empresa do website: o termo de
    inclusão de um convênio da MFU nascia na FOR, e o texto (razão social e
    CNPJ), o pedido de assinatura e os avisos saíam com a FOR. Os termos
    antigos na empresa errada a migração só REGISTRA (decisão 5 do
    coordenador): nota no chatter e log; a empresa fica como está."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Contrato = cls.env["gz.contrato"]
        cls.tipo_inclusao = cls.env.ref("gz_contratos_clinica.tipo_termo_inclusao")
        cls.tipo_adesao = cls.env.ref("gz_contratos_clinica.tipo_termo_adesao")
        cls.empresa_a = cls.env.company      # a do site (a ativa)
        cls.empresa_b = cls.env["res.company"].create({"name": "Unidade B dos termos (A3)"})
        cls.coop_b = cls._convenio("Cooperativa da unidade B (A3)", cls.empresa_b)
        cls.coop_todas = cls._convenio("Cooperativa de todas as unidades (A3)", False)

    @classmethod
    def _convenio(cls, nome, filial):
        convenio = cls.env["res.partner"].create({
            "name": nome, "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0,
            "convenio_company_id": filial.id if filial else False})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano — " + nome, "convenio_id": convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 10,
            "trocas_periodo_meses": 12, "dependentes_max": 5})
        return convenio

    def _familia(self, convenio, uc, cpf_titular, cpf_dependente, contato_em=False):
        """Titular com a adesão já enviada e um dependente novo, com a empresa
        ativa = A. Devolve (termo de adesão, termo de inclusão)."""
        titular = self._gz_paciente(
            "Titular %s" % uc, vat=cpf_titular, email="%s@termos-a3.test" % uc.lower(),
            company_id=contato_em.id if contato_em else False)
        v_tit = self.Vinculo.create({
            "paciente_id": titular.id, "convenio_id": convenio.id,
            "numero_identificacao": uc})
        self.Contrato._cron_gz_termos_enviar()   # a adesão sai: a inclusão é termo próprio
        dependente = self._gz_paciente("Dependente %s" % uc, vat=cpf_dependente)
        self.Vinculo.create({
            "paciente_id": dependente.id, "convenio_id": convenio.id,
            "tipo_titularidade": "dependente", "titular_id": titular.id,
            "numero_identificacao": uc})
        adesao = self.Contrato.search([("tipo_id", "=", self.tipo_adesao.id),
                                       ("vinculo_id", "=", v_tit.id)])
        inclusao = self.Contrato.search([("tipo_id", "=", self.tipo_inclusao.id),
                                         ("vinculo_id", "=", v_tit.id)])
        self.assertEqual((len(adesao), len(inclusao)), (1, 1),
                         "Um termo de adesão e um de inclusão")
        return adesao, inclusao

    def test_inclusao_nasce_na_filial_do_convenio(self):
        """Convênio da unidade B com a empresa ativa A (a do site): o termo, o
        texto e o pedido de assinatura são da B — também quando o contato do
        titular está na A (a unidade do convênio vem antes)."""
        self.assertEqual(self.env.company, self.empresa_a)
        for uc, cpfs, contato_em in (
                ("UC-A3-1", ("529.982.247-25", "111.444.777-35"), False),
                ("UC-A3-2", ("390.533.447-05", "153.509.460-56"), self.empresa_a)):
            adesao, inclusao = self._familia(self.coop_b, uc, *cpfs, contato_em=contato_em)
            self.assertEqual(inclusao.company_id, self.empresa_b,
                             "%s: o termo de inclusão é da unidade do convênio" % uc)
            self.assertEqual(adesao.company_id, self.empresa_b,
                             "%s: o de adesão (balcão) também" % uc)
            self.Contrato._cron_gz_termos_enviar()
            self.assertEqual(inclusao.estado, "em_assinatura", inclusao.envio_erro)
            self.assertEqual(inclusao.request_id.company_id, self.empresa_b,
                             "%s: o pedido de assinatura (e os avisos) também" % uc)
            self.assertIn("de %s" % self.empresa_b.name, str(inclusao.corpo_renderizado),
                          "%s: o texto cita a razão social da unidade do convênio" % uc)

    def test_convenio_sem_filial_usa_empresa_do_titular(self):
        """Guarda: convênio válido em todas as unidades — a empresa do contato
        do titular; sem ela, a empresa ativa (como antes)."""
        _adesao, inclusao = self._familia(self.coop_todas, "UC-A3-3", "276.437.648-08",
                                          "862.375.180-96", contato_em=self.empresa_b)
        self.assertEqual(inclusao.company_id, self.empresa_b)
        _adesao, inclusao = self._familia(self.coop_todas, "UC-A3-4", "529.982.247-25",
                                          "111.444.777-35")
        self.assertEqual(inclusao.company_id, self.empresa_a)

    def test_migracao_registra_sem_regravar(self):
        """Termo antigo na empresa errada, já com o titular (em assinatura,
        como o TINCL/2026/0002 de produção): a migração posta UMA nota e
        registra no log, sem regravar a empresa nem mexer no pedido; a 2ª
        execução não duplica. O termo certo e o de convênio sem filial ficam
        sem nota. (Sem assinar aqui: o PDF assinado precisa do wkhtmltopdf.)"""
        _adesao, errado = self._familia(self.coop_b, "UC-A3-5", "529.982.247-25",
                                        "111.444.777-35")
        self.Contrato._cron_gz_termos_enviar()
        self.assertEqual(errado.estado, "em_assinatura", errado.envio_erro)
        pedido = errado.request_id
        _adesao, certo = self._familia(self.coop_b, "UC-A3-6", "390.533.447-05",
                                       "153.509.460-56")
        _adesao, todas = self._familia(self.coop_todas, "UC-A3-7", "276.437.648-08",
                                       "862.375.180-96")
        # O legado (até a 19.0.2.7.0): o termo nasceu na empresa do site.
        self.env.cr.execute("UPDATE gz_contrato SET company_id = %s WHERE id = %s",
                            (self.empresa_a.id, errado.id))
        self.env.invalidate_all()
        Mensagem = self.env["mail.message"]
        ultima = Mensagem.search([], order="id desc", limit=1).id

        def notas(termo):
            return Mensagem.search([("model", "=", "gz.contrato"), ("res_id", "=", termo.id),
                                    ("id", ">", ultima)])

        with self.assertLogs("odoo.upgrade.gz_contratos_clinica", level="WARNING") as log:
            _migracao_a3().migrate(self.env.cr, "19.0.2.7.0")
        self.env.invalidate_all()
        self.assertIn(errado.name, "\n".join(log.output), "O termo sai no log da atualização")
        nota = notas(errado)
        self.assertEqual(len(nota), 1, "Uma nota no chatter do termo")
        self.assertEqual(nota.subtype_id, self.env.ref("mail.mt_note"), "Nota interna")
        self.assertIn(self.empresa_b.name, str(nota.body))
        self.assertIn(self.coop_b.name, str(nota.body))
        self.assertEqual(errado.company_id, self.empresa_a, "A empresa do termo fica como está")
        self.assertEqual((errado.estado, errado.request_id), ("em_assinatura", pedido),
                         "O termo e o pedido de assinatura seguem como estavam")
        self.assertFalse(notas(certo) | notas(todas), "Termo na unidade certa: sem nota")
        _migracao_a3().migrate(self.env.cr, "19.0.2.7.0")
        self.assertEqual(len(notas(errado)), 1, "A 2ª execução não duplica a nota")
        self.assertEqual(errado.company_id, self.empresa_a)
