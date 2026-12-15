# -*- coding: utf-8 -*-
"""Isolamento de quem NÃO tem papel na clínica (AC5, onda a4 do autoatendimento, 16/10/2026).

Achado 3 da auditoria independente de 16/10/2026 (e §6.3 da decisão do autoatendimento):

* o vínculo de convênio (`gz.clinica.paciente.convenio`) tinha ACL de leitura SEM grupo — portal e
  público liam UC, titular, família e "aguardando aprovação" de todas as unidades por RPC;
* 17 ACLs do `gz_clinica` estavam abertas a `base.group_user`, entre elas consentimento,
  pré-autorização, versão do prontuário, lista de espera, indicação, pontos e pedidos de alteração
  cadastral do portal. Sem menu — mas pela URL e por RPC.

Com o usuário mínimo da secretária (`gz_clinica_adesao.group_conferencia`, que implica só
`base.group_user`), isso virou vazamento entre unidades. O usuário "só interno" daqui é o mesmo que a
secretária para os ACLs deste módulo (o grupo dela não tem ACL no `gz_clinica`); a regra que a limita
aos vínculos da unidade é do `gz_clinica_adesao` (`tests/test_isolamento.py`, que reaproveita a lista
abaixo).

Os cinco papéis da clínica continuam com a MESMA permissão de antes em cada modelo restringido (a
soma da linha de `base.group_user` com a do papel): o que muda é só para quem não tem papel.
"""
from odoo.exceptions import AccessError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from .comum import marca_do_servidor

#: Modelos do `gz_clinica` que o usuário interno SEM papel na clínica ainda lê, e por quê. Fora
#: desta lista, ler é AccessError (teste-varredura abaixo). Nenhum traz dado clínico ou pessoal,
#: exceto o vínculo — que todo interno lê (contratos, faturamento, CRM) e que, para a secretária,
#: a regra de grupo do `gz_clinica_adesao` limita aos da unidade dela.
LIDOS_POR_TODO_INTERNO = {
    "gz.clinica.paciente.convenio": "vínculo de convênio: lido por todo interno (termos, faturamento, "
                                    "CRM); a secretária só vê os da unidade (regra do gz_clinica_adesao)",
    "gz.clinica.cid10": "catálogo CID-10, sem pessoa; leitura pública (site e portal)",
    "gz.clinica.especialidade": "catálogo de especialidades; leitura pública (agendamento do site)",
    "gz.clinica.consultorio": "catálogo de consultórios; leitura pública (agendamento do site)",
    "gz.clinica.tipo.consulta": "catálogo de tipos de consulta; leitura pública (agendamento do site)",
    "gz.clinica.documento.revisao": "texto publicado dos documentos públicos (política, termos)",
    "gz.clinica.substancia.alergenica": "catálogo de substâncias (nomes), sem paciente",
    "gz.clinica.recompensa": "catálogo de recompensas do clube de pontos",
    "gz.clinica.referral.evento": "tabela das regras de pontos (configuração), sem pessoa",
    "gz.clinica.fechamento": "feriados e recessos da clínica (calendário da agenda)",
    "gz.clinica.cidade": "catálogo de cidades: painel de filtros da lista de contatos",
    "gz.clinica.papel": "catálogo dos papéis do contato: painel de filtros da lista de contatos",
}

PAPEIS = ("gz_clinica.group_recepcao", "gz_clinica.group_enfermagem", "gz_clinica.group_medico",
          "gz_clinica.group_dentista", "gz_clinica.group_gestor")
OPERACOES = ("read", "write", "create", "unlink")

#: O acesso EFETIVO de cada papel em `entrega-1610a` (linha de `base.group_user` + a do papel) nos
#: modelos que saíram de `base.group_user`. "rwcu" = ler, gravar, criar, apagar.
ANTES = {
    "gz.clinica.consentimento": dict.fromkeys(PAPEIS, "1110"),
    "gz.clinica.pre.autorizacao": dict.fromkeys(PAPEIS, "1110"),
    "gz.clinica.consulta.versao": dict.fromkeys(PAPEIS, "1000"),
    "gz.clinica.consulta.reabertura": dict.fromkeys(PAPEIS, "1000"),
    "gz.clinica.lista.espera": dict.fromkeys(PAPEIS, "1110"),
    "gz.clinica.frequencia": dict(dict.fromkeys(PAPEIS, "1000"), **{"gz_clinica.group_gestor": "1111"}),
    "gz.clinica.ponto.movimento": dict(dict.fromkeys(PAPEIS, "1000"),
                                       **{"gz_clinica.group_gestor": "1110"}),
    "gz.clinica.indicacao": dict(dict.fromkeys(PAPEIS, "1110"), **{"gz_clinica.group_gestor": "1111"}),
    "gz.clinica.resgate": dict(dict.fromkeys(PAPEIS, "1110"), **{"gz_clinica.group_gestor": "1111"}),
    "gz.clinica.solicitacao.cadastro": dict(dict.fromkeys(PAPEIS, "1110"),
                                            **{"gz_clinica.group_gestor": "1111"}),
}


def modelos_do_gz_clinica(env):
    """Os modelos que o `gz_clinica` DEFINE (não os que ele estende), concretos."""
    return sorted(nome for nome, modelo in env.registry.items()
                  if modelo._original_module == "gz_clinica" and not modelo._abstract)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac5")
class TestIsolamentoAcesso(HttpCase):
    """Testes da tarefa AC5 (onda a4)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # `search_read` por RPC é rota "readonly"; o registro de RPC do gz_mcp
        # (`gz_mcp/controllers/call_kw_logger.py`) abre um cursor de escrita dentro dela, o que o
        # cursor de TESTE recusa (e só loga ERROR). Em produção o cursor novo é real e grava.
        cls.set_registry_readonly_mode(False)
        env = cls.env
        cls.so_interno = new_test_user(env, login="ac5_so_interno", groups="base.group_user")
        cls.portal = new_test_user(env, login="ac5_portal", groups="base.group_portal")
        convenio = env["res.partner"].create({
            "name": "Cooperativa AC5", "is_company": True, "is_convenio": True})
        titular = env["res.partner"].create({"name": "Titular AC5", "is_paciente": True, "data_nascimento": "1985-01-01"})
        cls.portal.partner_id.write({"is_paciente": True, "data_nascimento": "1985-01-01"})
        Vinculo = env["gz.clinica.paciente.convenio"].with_context(gz_termos_desligados=marca_do_servidor())
        cls.vinculo = Vinculo.create({
            "paciente_id": titular.id, "convenio_id": convenio.id,
            "numero_identificacao": "UC-AC5-1"})
        # O do próprio associado do portal: nem o dele sai por RPC (o portal lê em `sudo`,
        # depois da sessão).
        cls.vinculo_portal = Vinculo.create({
            "paciente_id": cls.portal.partner_id.id, "convenio_id": convenio.id,
            "numero_identificacao": "UC-AC5-2"})

    # ── 1. Portal e público não leem vínculo (antes: ACL sem grupo) ──────────────────
    def test_portal_e_publico_nao_leem_vinculos(self):
        ids = (self.vinculo | self.vinculo_portal).ids
        publico = self.env.ref("base.public_user")
        for usuario in (self.portal, publico):
            with self.subTest(usuario=usuario.login):
                Vinculo = self.env["gz.clinica.paciente.convenio"].with_user(usuario)
                self.assertFalse(Vinculo.has_access("read"))
                with self.assertRaises(AccessError):
                    Vinculo.search_read([("id", "in", ids)], ["numero_identificacao"])
                with self.assertRaises(AccessError):
                    Vinculo.browse(ids).read(["paciente_id", "numero_identificacao"])

    def test_portal_nao_le_vinculos_por_rpc(self):
        self.authenticate(self.portal.login, self.portal.login)
        with self.assertRaises(JsonRpcException) as erro:
            self.make_jsonrpc_request(
                "/web/dataset/call_kw/gz.clinica.paciente.convenio/search_read", {
                    "model": "gz.clinica.paciente.convenio", "method": "search_read",
                    "args": [[]], "kwargs": {"fields": ["numero_identificacao", "paciente_id"]}})
        self.assertIn("AccessError", str(erro.exception))

    def test_interno_continua_lendo_vinculos(self):
        """Guarda: o ACL passou a `base.group_user` — contratos, faturamento e CRM leem."""
        Vinculo = self.env["gz.clinica.paciente.convenio"].with_user(self.so_interno)
        self.assertEqual(Vinculo.search([("id", "in", self.vinculo.ids)]), self.vinculo)
        self.assertFalse(Vinculo.has_access("write"))

    # ── 2. Varredura: interno sem papel não lê modelo do gz_clinica fora da lista ─────
    def test_interno_sem_papel_nao_le_modelo_clinico(self):
        modelos = modelos_do_gz_clinica(self.env)
        self.assertIn("gz.clinica.consulta", modelos)
        self.assertFalse(set(LIDOS_POR_TODO_INTERNO) - set(modelos),
                         "a lista de exceções só tem modelos do gz_clinica")
        lidos = [nome for nome in modelos
                 if self.env[nome].with_user(self.so_interno).has_access("read")]
        self.assertEqual(
            sorted(set(lidos) - set(LIDOS_POR_TODO_INTERNO)), [],
            "Modelo do gz_clinica legível por qualquer usuário interno (inclusive a secretária "
            "da conferência). Restrinja aos papéis da clínica ou justifique em "
            "LIDOS_POR_TODO_INTERNO.")

    def test_acls_abertos_do_modulo_so_nas_excecoes(self):
        """As linhas de `base.group_user` do gz_clinica são só as das exceções (e a trilha de
        acesso ao prontuário, que é só de criação: todo acesso de qualquer interno é registrado)."""
        acls = self.env["ir.model.access"].search([
            ("group_id", "in", [self.env.ref("base.group_user").id, False])])
        do_modulo = acls.filtered(
            lambda a: a.get_external_id().get(a.id, "").startswith("gz_clinica."))
        com_leitura = sorted(set(do_modulo.filtered("perm_read").model_id.mapped("model")))
        self.assertEqual(sorted(set(com_leitura) - set(LIDOS_POR_TODO_INTERNO)), [])
        sem_leitura = do_modulo.filtered(lambda a: not a.perm_read)
        self.assertEqual(sorted(set(sem_leitura.model_id.mapped("model"))),
                         ["gz.clinica.acesso.log"])

    # ── Guarda: os cinco papéis continuam como antes ───────────────────────────────
    def test_papeis_da_clinica_mantem_o_acesso(self):
        usuarios = {papel: new_test_user(self.env, login="ac5_%s" % papel.split(".")[1],
                                         groups="base.group_user,%s" % papel)
                    for papel in PAPEIS}
        for modelo, por_papel in ANTES.items():
            for papel, esperado in por_papel.items():
                with self.subTest(modelo=modelo, papel=papel):
                    Modelo = self.env[modelo].with_user(usuarios[papel])
                    obtido = "".join(str(int(Modelo.has_access(op))) for op in OPERACOES)
                    self.assertEqual(obtido, esperado)
