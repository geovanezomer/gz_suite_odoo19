# -*- coding: utf-8 -*-
"""Obra 2011 (ciclo do contrato), onda 4, tarefa O4A — a PORTA ÚNICA no balcão (plano §5 itens 4–5;
parecer 04: C14, UX-1 a UX-7, PRD-1).

Na ficha da família, "O que a pessoa quer fazer?": os 7 cartões (Atualizar dados · Incluir
dependente · Tirar dependente / Pôr outra pessoa no lugar · Trocar a conta de luz · Cancelar o
contrato · Voltar a ser associado · Virar titular). O SERVIDOR decide quais valem para a família e
para a pessoa buscada (os outros somem) e para onde cada um leva. Nenhum formulário novo (veto do
comprador leigo): cada cartão abre a tela que JÁ existe —

* Atualizar dados, Incluir dependente, Pôr outra pessoa no lugar e Trocar a conta de luz: o "Editar
  contrato" RECORTADO pela intenção (`gz.recepcao.editar._gz_recorte`): as outras partes ficam
  recolhidas (continuam no formulário: o servidor lê tudo, como sempre), só a escolhida aberta;
* Tirar dependente: o termo de exclusão da FR14 (`/saida`), já com o titular achado e a pessoa
  marcada (o CPF vai por POST, nunca na URL);
* Cancelar o contrato e Voltar a ser associado: as rotas da O4B quando existem
  (`gz.recepcao.familia._gz_o4b_cartoes` → `/familia/<t>/cancelar` e `/familia/<t>/voltar`);
  sem ele (a base sem a O4B), os dois cartões SOMEM (decisão do coordenador, 25/11);
* Virar titular: o dependente adulto sai pelo termo de exclusão que o TITULAR assina (o mesmo papel
  da FR14), marcado pelo servidor — na assinatura a saída é a do núcleo para quem vai ter o próprio
  contrato (`gz_sair_para_ser_titular`, O2C: não gasta vaga de substituição; o contrato novo até 30
  dias herda o prazo para uso do desconto); depois, o "Abrir um Contrato novo" que já existe. Quem
  está "sem titular" (O2A) abre o Contrato novo já preenchido;
* Sair do convênio (assinado por ele) (Q49/Q49a, obra 0512: substitui a O9 de 08/11, que mandava a
  saída do adulto ao gestor como "separacao", e a D4(a)): ação na linha do dependente ADULTO; a tela
  mostra o que vai acontecer e gera o termo de exclusão da FR14 que o PRÓPRIO dependente assina no
  papel (o contratante é ele: `gz_contratos_clinica`, `_gz_termo_assinante`); anexado o papel, a
  saída é a do núcleo (`gz_sair_pelo_proprio`: sem gestor, sem UC dele, sem multa, sem gastar vaga
  de substituição, o titular avisado);
* Mudar de titular (Q44, obra 0512: volta para a RECEPÇÃO, desfazendo a F3.4 da obra 2811): ação
  na linha do dependente ativo; a tela pede o CPF do novo titular, mostra a prévia do núcleo
  (`gz_mudar_titular_previa`) e conclui pela regra do núcleo (`gz_mudar_titular`); o termo de
  inclusão da família nova sai pelos gatilhos de sempre (`gz_contratos_clinica`) e quem assina é o
  NOVO titular;
* Com o gestor (obra 2811, F2.4: uma porta só, o "Registrar para o gestor" `GES/`): Transferir
  titularidade por óbito ou por separação (o registro já com o motivo `falecimento` ou
  `separacao`) e Trocar de cooperativa (o registro com o motivo "outro" e a frase pronta) — a
  recepção registra, o gestor conclui no Odoo (`gz.clinica.transferencia`, a troca de convênio). A
  tela antiga do balcão `/transferir` redireciona para o registro.

O glossário único (§5.5) mora em `GLOSSARIO`/`PROIBIDOS`: o teste-catraca (`test_o4a_porta`) varre
as telas do balcão e falha se um termo proibido voltar. Vermelho só na recusa (UX-7)."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica_adesao.models.adesao import cpf_valido, so_digitos
from odoo.addons.gz_clinica_adesao.models.higiene import nome_seguro, primeiro_nome_seguro

from .consultas import cpf_formatado
from .editar import _moeda_br
from .saida import SAIDAS_POR_HORA, TEXTO_TETO

AREA = "/recepcao/contratos"
#: as intenções que recortam o "Editar contrato" (o código vai na URL; o servidor decide o recorte)
INTENCOES = ("dados", "incluir", "trocar", "conta_luz")
#: as partes do "Editar contrato" que o recorte abre por intenção (as outras ficam recolhidas)
PARTES_POR_INTENCAO = {
    "dados": ("dados", "familia"),
    "incluir": ("incluir",),
    "trocar": ("familia", "incluir"),
    "conta_luz": ("dados",),
}
TITULOS_INTENCAO = {
    "dados": ("Atualizar dados",
              "Corrija o endereço, a grafia do nome ou os dados de um dependente. Telefone e "
              "e-mail do titular: \"Atualizar contato\"."),
    "incluir": ("Incluir dependente",
                "Preencha quem entra. O titular assina no celular; até lá nada muda."),
    "trocar": ("Pôr outra pessoa no lugar",
               "Escolha quem sai e preencha quem entra: os dois vão num termo só."),
    "conta_luz": ("Trocar a conta de luz",
                  "A conta de luz nova precisa estar no nome do titular. A família toda passa "
                  "para ela; o plano e os prazos continuam, sem multa."),
}
#: os campos obrigatórios do bloco "Dados do titular e endereço" (com um deles vazio o bloco não
#: se recolhe: o navegador não deixaria enviar um campo obrigatório escondido)
OBRIGATORIOS_DADOS = ("nome", "nascimento", "sexo", "cep", "uc", "endereco", "numero", "cidade",
                      "uf")
#: o motivo da saída de quem vai virar titular (gravado no termo pelo servidor)
MOTIVO_VIRAR_TITULAR = "Vai ter o próprio contrato (virar titular)"
#: Q49: o motivo da saída assinada pelo próprio dependente adulto (gravado no termo pelo servidor)
MOTIVO_PELO_PROPRIO = "A pedido próprio (assinado pelo dependente)"
#: Q49: o rótulo da ação na linha do dependente adulto
ROTULO_SAIR_PROPRIO = "Sair do convênio (assinado por ele)"
#: "Trocar de cooperativa" vira registro "a conferir" do gestor (O5B: só ele troca, no Odoo)
FRASE_COOPERATIVA = ("Quer trocar para outra cooperativa ou convênio (conta de luz de outra "
                     "distribuidora). O gestor confere e conclui no Odoo (Trocar de cooperativa).")

#: O GLOSSÁRIO ÚNICO (plano §5.5; parecer 04 §6): o termo que vale, do botão à mensagem
GLOSSARIO = {
    "atualizar": "Atualizar dados",
    "incluir": "Incluir dependente",
    "tirar": "Tirar dependente",
    "trocar": "Pôr outra pessoa no lugar",
    "conta_luz": "Trocar a conta de luz",
    "cancelar": "Cancelar o contrato",
    "voltar": "Voltar a ser associado",
    "virar_titular": "Virar titular",
    "vagas": "vagas de substituição: restam %d",
    "prazo": "prazo para uso do desconto",
}
#: o que NÃO pode voltar às telas do balcão (o teste-catraca procura cada um como está escrito):
#: "carência" é de plano de saúde (proibida); os outros são os nomes antigos da mesma ação (UX-2,
#: UX-3) — o nome do DOCUMENTO ("termo de exclusão") continua: é o que está impresso no PDF
PROIBIDOS = ("carência", "Carência", "carencia", "CARÊNCIA", "Excluir este dependente",
             "Excluir um dependente", "Excluir dependente", "Sai do contrato",
             "Trocar por outra pessoa", "Troca de UC", "aditivo de UC", "Só registrar o pedido",
             "Exclusão ou cancelamento", "troca(s)", "readesão", "Readesão")


def vagas_texto(restam):
    return GLOSSARIO["vagas"] % max(0, restam)


class GzRecepcaoFamiliaPorta(models.AbstractModel):
    _inherit = "gz.recepcao.familia"

    # ── a ficha: os cartões ────────────────────────────────────────────
    @api.model
    def _gz_ficha(self, unidade, titular, destaque_id=None, todos=False):
        ficha = super()._gz_ficha(unidade, titular, destaque_id=destaque_id, todos=todos)
        titular = titular.sudo()
        pedido = self._gz_pedido_aberto(unidade, titular)
        cartoes = self._gz_cartoes(unidade, titular, pedido)
        ficha.update({
            "cartoes": cartoes["familia"],
            "cartoes_gestor": cartoes["gestor"],
            "cartoes_aviso": cartoes["aviso"],
            "pessoa_livre": self._gz_pessoa_livre(unidade, titular, destaque_id),
            "vagas": self._gz_vagas_substituicao(titular) if titular.ativo else "",
        })
        # cada dependente ativo ganha as ações DELE (Tirar · Mudar de titular · Virar titular)
        pessoas = {v.id: v for v in self._gz_pessoas(titular)}
        for linha in ficha["pessoas"]:
            vinculo = pessoas.get(linha["id"])
            linha["acoes"] = self._gz_acoes_da_pessoa(unidade, titular, vinculo, pedido) \
                if vinculo else []
        # o "Transferir titularidade" mora agora no grupo "Com o gestor" e o "Incluir ou tirar
        # dependente" virou os cartões (não duplicam no topo); o "Ver o andamento" fica
        ficha["transferir_url"] = ""
        if not pedido:
            ficha["principal"] = None
        return ficha

    @api.model
    def _gz_editar_url(self, unidade, titular, intencao=None):
        url = self.env["gz.recepcao.editar"]._gz_url(titular, unidade)
        return "%s?intencao=%s" % (url, intencao) if url and intencao else url

    @api.model
    def _gz_cpf_titular(self, titular):
        digitos = so_digitos(titular.sudo().paciente_id.vat or "")
        return digitos if len(digitos) == 11 and cpf_valido(digitos) else ""

    @api.model
    def _gz_form_saida(self, tipo, titular, dependente=None):
        """O POST para a tela da FR14 (`/saida`) com o titular já achado: o CPF vai no corpo,
        nunca na URL. Sem CPF válido (o cadastro antigo), a tela de sempre (o CPF é digitado)."""
        cpf = self._gz_cpf_titular(titular)
        if not cpf:
            return None
        campos = [("tipo", tipo), ("cpf", cpf)]
        if tipo == "exclusao":
            campos.append(("motivo", "pedido_titular"))
            if dependente:
                campos.append(("dep", str(dependente.id)))
        return {"action": AREA + "/saida", "campos": campos}

    @api.model
    def _gz_o4b(self, unidade, titular):
        """As rotas da O4B ("Cancelar a partir da pessoa", "Voltar a ser associado" pré-preenchido
        pelo CPF): {"voltar_url", "cancelar_url"} — vazio = o cartão some. Sem o método da O4B,
        {"voltar_url": "", "cancelar_url": ""}: os dois cartões somem (o coordenador junta)."""
        metodo = getattr(self, "_gz_o4b_cartoes", None)
        if not metodo:
            return {"voltar_url": "", "cancelar_url": ""}
        return dict({"voltar_url": "", "cancelar_url": ""}, **(metodo(unidade, titular) or {}))

    @api.model
    def _gz_cartao(self, codigo, titulo, frase, icone, url="", form=None, tom="acao"):
        return {"codigo": codigo, "titulo": titulo, "frase": frase, "icone": icone,
                "url": url, "form": form, "tom": tom}

    @api.model
    def _gz_cartoes(self, unidade, titular, pedido):
        """{"familia", "gestor", "aviso"}: os cartões que valem para ESTA família hoje (o resto
        some). Titular ativo: Atualizar dados, Incluir, Tirar / Pôr no lugar (com dependente),
        Trocar a conta de luz, Cancelar; e, com o gestor (o registro `GES/`), Transferir
        titularidade por óbito e por separação (com dependente) e Trocar de cooperativa (o "Mudar
        de titular" é da recepção, na linha de cada dependente: Q44). Titular cancelado: só Voltar a ser associado. Em conferência: nenhum (o
        "Ver o andamento" do topo). Falecido: nenhum (o gestor resolve)."""
        titular = titular.sudo()
        pessoa = titular.paciente_id
        vazio = {"familia": [], "gestor": [], "aviso": ""}
        if pessoa.falecido:
            if titular.ativo and not self._gz_tem_dependente_adulto(titular):
                # Q47: ninguém da família pode assumir — o caminho que existe é o cancelamento
                return dict(vazio, aviso=_(
                    "Titular falecido e nenhum dependente adulto (18 anos ou mais): a família não "
                    "passa a ninguém. O gestor usa \"Cancelar por falecimento (sem multa)\"."))
            return dict(vazio, aviso=_("Titular falecido: o gestor resolve o contrato (transferir "
                                       "ou cancelar sem multa)."))
        o4b = self._gz_o4b(unidade, titular)
        if not titular.ativo:
            if titular.aguardando_aprovacao or pedido:
                return dict(vazio, aviso=_("Contrato em conferência: acompanhe em \"Ver o "
                                           "andamento\"."))
            voltar = o4b["voltar_url"]
            if not voltar:
                return vazio
            return dict(vazio, familia=[self._gz_cartao(
                "voltar", GLOSSARIO["voltar"],
                _("Contrato novo para %s: os prazos recomeçam e vale o plano de hoje.")
                % (primeiro_nome_seguro(pessoa.name or "") or nome_seguro(pessoa.name or "")),
                "desfazer", url=voltar)])
        dependentes = self._gz_pessoas(titular).filtered(
            lambda v: v != titular and v.ativo and v.tipo_titularidade == "dependente")
        editar = self._gz_editar_url(unidade, titular)
        eletronica = self.env["gz.recepcao.saida"]._gz_eletronica()
        familia, aviso = [], ""
        if pedido:
            aviso = _("Há um pedido em andamento nesta família: incluir, pôr outra pessoa no lugar "
                      "e trocar a conta de luz esperam ele terminar (\"Ver o andamento\").")
        atualizar = self._gz_editar_url(unidade, titular, "dados") if editar and not pedido \
            else self.env["gz.recepcao.contato"]._gz_url(titular, unidade)
        if atualizar:
            familia.append(self._gz_cartao(
                "atualizar", GLOSSARIO["atualizar"],
                _("Endereço, grafia do nome, dados de um dependente. Telefone e e-mail: com "
                  "código no celular novo."), "documento", url=atualizar))
        if editar and not pedido:
            familia.append(self._gz_cartao(
                "incluir", GLOSSARIO["incluir"],
                _("Entra mais uma pessoa. O titular assina no celular; a mensalidade muda "
                  "depois."), "mais", url=self._gz_editar_url(unidade, titular, "incluir")))
        if dependentes:
            form = self._gz_form_saida("exclusao", titular)
            familia.append(self._gz_cartao(
                "tirar", GLOSSARIO["tirar"],
                (_("A pessoa sai, o contrato continua. O titular assina no papel ou no celular.")
                 if eletronica else
                 _("A pessoa sai, o contrato continua. O titular assina aqui, no papel.")),
                "dependentes", url="" if form else AREA + "/saida?tipo=exclusao", form=form))
            if editar and not pedido:
                frase = _("Sai um, entra outro, num termo só.")
                vagas = self._gz_vagas_substituicao(titular)
                if vagas:
                    frase = "%s %s." % (frase, vagas[:1].upper() + vagas[1:])
                familia.append(self._gz_cartao(
                    "trocar", GLOSSARIO["trocar"], frase, "trocar",
                    url=self._gz_editar_url(unidade, titular, "trocar")))
        if editar and not pedido:
            familia.append(self._gz_cartao(
                "conta_luz", GLOSSARIO["conta_luz"],
                _("Conta nova no nome do titular, na mesma cooperativa. A família toda passa; "
                  "sem multa, os prazos continuam."), "local",
                url=self._gz_editar_url(unidade, titular, "conta_luz")))
        cancelar = {"url": o4b["cancelar_url"], "form": None} if o4b["cancelar_url"] else None
        if cancelar:
            familia.append(self._gz_cartao(
                "cancelar", GLOSSARIO["cancelar"],
                _("O titular e os dependentes perdem o desconto. A tela mostra a multa (ou os 7 "
                  "dias) antes de imprimir."), "saida", tom="alerta", **cancelar))
        gestor = []
        base = "%s/familia/%d" % (AREA, titular.id)
        if dependentes:
            # obra 2811 (F2.4, ENG-5): óbito e separação têm uma porta só, o registro para o
            # gestor, já com o motivo (como a troca de cooperativa); a tela `/transferir` saiu.
            # Q47 (obra 0512): só ADULTO assume; sem dependente adulto, o óbito aponta o
            # "Cancelar por falecimento (sem multa)" (a regra de adulto é do núcleo)
            obito = _("O titular faleceu e outro da família assume. Registre para o gestor; ele "
                      "confere a certidão e conclui.")
            if not self._gz_tem_dependente_adulto(titular):
                obito = _("Nenhum dependente tem 18 anos: ninguém assume. Registre para o gestor; "
                          "com a certidão, ele usa \"Cancelar por falecimento (sem multa)\".")
            gestor.append(self._gz_cartao(
                "transferir_falecimento", _("Transferir titularidade: óbito"), obito,
                "pacote", url="%s/gestor?motivo=falecimento" % base, tom="neutro"))
            gestor.append(self._gz_cartao(
                "transferir_separacao", _("Transferir titularidade: separação"),
                _("Um dependente adulto segue sem o titular. Registre para o gestor; ele confere "
                  "e conclui."),
                "pacote", url="%s/gestor?motivo=separacao" % base, tom="neutro"))
        gestor.append(self._gz_cartao(
            "cooperativa", _("Trocar de cooperativa"),
            _("Conta de luz de outra cooperativa ou convênio. O gestor confere e conclui."),
            "unidade", url="%s/familia/%d/cooperativa" % (AREA, titular.id), tom="neutro"))
        return {"familia": familia, "gestor": gestor, "aviso": aviso}

    @api.model
    def _gz_tem_dependente_adulto(self, titular):
        """Algum dependente ATIVO da família é adulto hoje (a regra do núcleo, `_gz_e_adulto`, na
        data da unidade da regra)? Só adulto assume a família (Q47)."""
        titular = titular.sudo()
        empresa = titular._gz_empresa_da_regra()
        dependentes = self._gz_pessoas(titular).filtered(
            lambda v: v != titular and v.ativo and v.tipo_titularidade == "dependente")
        return any(titular._gz_e_adulto(v.paciente_id, empresa) for v in dependentes)

    # ── as ações de cada dependente ────────────────────────────────────
    @api.model
    def _gz_adulto(self, pessoa, unidade):
        """`pessoa` é adulta hoje na `unidade`? A regra é do núcleo (Q47, `_gz_e_adulto`: 18 anos
        na data da unidade, com a data de nascimento) — não é reimplementada aqui."""
        return self.env["gz.clinica.paciente.convenio"]._gz_e_adulto(pessoa, unidade)

    @api.model
    def _gz_acoes_da_pessoa(self, unidade, titular, vinculo, pedido):
        """As ações do dependente ATIVO na linha dele (as que não valem somem): Tirar dependente
        (o termo da FR14 já com ele marcado), Mudar de titular (Q44: a recepção, com a prévia do
        núcleo) e, adulto, Virar titular e Sair do convênio (assinado por ele) (Q49)."""
        titular = titular.sudo()
        if not titular.ativo or vinculo == titular or not vinculo.ativo \
                or vinculo.tipo_titularidade != "dependente" or vinculo.paciente_id.falecido:
            return []
        acoes = []
        form = self._gz_form_saida("exclusao", titular, vinculo)
        if form:
            acoes.append({"codigo": "tirar", "rotulo": GLOSSARIO["tirar"], "url": "",
                          "form": form})
        base = "%s/familia/%d" % (AREA, titular.id)
        acoes.append({"codigo": "mudar_titular", "rotulo": _("Mudar de titular"),
                      "url": "%s/mudar_titular/%d" % (base, vinculo.id), "form": None})
        if self._gz_adulto(vinculo.paciente_id, unidade):
            acoes.append({"codigo": "virar_titular", "rotulo": GLOSSARIO["virar_titular"],
                          "url": "%s/virar_titular/%d" % (base, vinculo.id), "form": None})
        if not self._gz_recusa_adulto(vinculo):
            # Q49: o dependente ADULTO assina a própria saída (a regra de adulto é do núcleo)
            acoes.append({"codigo": "sair_proprio", "rotulo": ROTULO_SAIR_PROPRIO,
                          "url": "%s/sair_proprio/%d" % (base, vinculo.id), "form": None})
        return acoes

    # ── a pessoa buscada que está fora da família (O2A: "sem titular") ──
    @api.model
    def _gz_vinculo_fora(self, titular, vinculo_id):
        """O vínculo de DEPENDENTE desta família (mesmo titular, mesmo convênio) que já não está
        nela, ou vazio."""
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        if not isinstance(vinculo_id, int):
            return Vinculo
        titular = titular.sudo()
        return Vinculo.with_context(active_test=False).search([
            ("id", "=", vinculo_id), ("tipo_titularidade", "=", "dependente"),
            ("titular_id", "=", titular.paciente_id.id),
            ("convenio_id", "=", titular.convenio_id.id), ("ativo", "=", False),
            ("aguardando_aprovacao", "=", False)], limit=1)

    @api.model
    def _gz_pessoa_livre(self, unidade, titular, destaque_id):
        """A pessoa buscada que SAIU desta família (pela cascata do cancelamento ou por um termo
        de exclusão) e não tem outro vínculo no convênio: está livre (esclarecimento do dono,
        24/11). Os cartões dela: "Entrar como dependente de outro titular" e, adulta, "Virar
        titular" (o Contrato novo já preenchido)."""
        vinculo = self._gz_vinculo_fora(titular, destaque_id)
        if not vinculo:
            return None
        pessoa = vinculo.paciente_id
        if pessoa.falecido or vinculo.gz_situacao_familia not in ("sem_titular", "inativo"):
            return None
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        if Vinculo.search_count([("paciente_id", "=", pessoa.id), ("ativo", "=", True),
                                 ("convenio_id", "=", vinculo.convenio_id.id)]):
            return None
        primeiro = primeiro_nome_seguro(pessoa.name or "") or nome_seguro(pessoa.name or "")
        situacao = vinculo.gz_situacao_familia_texto if vinculo.gz_situacao_familia == \
            "sem_titular" else _("Saiu do contrato de %s — pode entrar como dependente de outro "
                                 "titular ou virar titular") % nome_seguro(titular.paciente_id.name
                                                                            or "")
        cartoes = [self._gz_cartao(
            "entrar_outro", _("Entrar como dependente de outro titular"),
            _("Busque o titular da outra família e use \"Incluir dependente\" na ficha dele."),
            "dependentes", url=AREA + "/dependentes")]
        if self._gz_adulto(pessoa, unidade) and so_digitos(pessoa.vat or ""):
            cartoes.append(self._gz_cartao(
                "virar_titular", GLOSSARIO["virar_titular"],
                _("Contrato novo para %s, com a conta de luz no nome dele. Até 30 dias depois de "
                  "sair, o prazo para uso do desconto continua contando.") % primeiro,
                "bandeira", url="%s/contrato/novo?livre=%d" % (AREA, vinculo.id)))
        return {"id": vinculo.id, "nome": nome_seguro(pessoa.name or ""), "primeiro": primeiro,
                "situacao": situacao, "cartoes": cartoes}

    @api.model
    def _gz_contrato_novo_livre(self, unidade, vinculo_id):
        """O Contrato novo de quem está livre (o vínculo de dependente que saiu, desta unidade):
        {"nome", "cpf", "nascimento"} — nunca o contato. Outro vínculo, de outra unidade, menor, sem
        CPF ou ainda numa família → {} (o formulário abre vazio)."""
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        if not unidade or not isinstance(vinculo_id, int):
            return {}
        vinculo = Vinculo.with_context(active_test=False).search([
            ("id", "=", vinculo_id), ("tipo_titularidade", "=", "dependente"),
            ("ativo", "=", False), ("aguardando_aprovacao", "=", False),
            ("convenio_id.convenio_company_id", "in", [unidade.id, False])], limit=1)
        if not vinculo:
            return {}
        titular = vinculo._gz_vinculo_titular_da_familia()
        livre = self._gz_pessoa_livre(unidade, titular, vinculo.id) if titular else None
        if not livre or not any(c["codigo"] == "virar_titular" for c in livre["cartoes"]):
            return {}
        pessoa = vinculo.paciente_id
        return {"nome": pessoa.name or "", "cpf": cpf_formatado(pessoa.vat),
                "nascimento": pessoa.data_nascimento.isoformat()}

    # ── "vagas de substituição: restam N" ──────────────────────────────
    @api.model
    def _gz_vagas_substituicao(self, titular, gastas=0):
        """O limite de trocas do plano em palavras do associado (glossário): "vagas de
        substituição: restam N" — pela conta do núcleo (`gz_previa_entrada`, as do período). Plano
        sem limite numérico: "" (a tela não fala do que não existe)."""
        titular = titular.sudo()
        if not titular.ativo or titular.tipo_titularidade != "titular" or not titular.plano_id:
            return ""
        # uma substituição hipotética (sai 1, entra 1): o limite de dependentes não interfere e o
        # núcleo conta as do período (`trocas_usadas` vem mesmo quando a resposta é recusa)
        previa = titular.gz_previa_entrada(saem=1, entram=1)
        maximo = previa.get("trocas_max") or 0
        if not maximo:
            return ""
        return vagas_texto(maximo - (previa.get("trocas_usadas") or 0) - (gastas or 0))

    # ── Virar titular (D4; O2C) ────────────────────────────────────────
    @api.model
    def _gz_janela_virar_titular(self, unidade, titular, vinculo):
        """O que a tela "Virar titular" mostra — "O que vai acontecer", calculado aqui."""
        titular, vinculo = titular.sudo(), vinculo.sudo()
        pessoa = vinculo.paciente_id
        primeiro = primeiro_nome_seguro(pessoa.name or "") or nome_seguro(pessoa.name or "")
        nome_titular = nome_seguro(titular.paciente_id.name or "")
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        conta = Vinculo.gz_mensalidade_da_familia(titular.paciente_id, titular.convenio_id)
        valor = (titular.convenio_id.valor_dependente or 0.0)
        antes = conta.get("total") or 0.0
        # Q47: o texto da recusa é o do núcleo (sem data de nascimento ou menor de 18 anos)
        recusa = self._gz_recusa_adulto(vinculo, acao=_("ter o próprio contrato"))
        if not recusa:
            recusa = vinculo._gz_recusa_saida()     # Q60: a recusa única do núcleo
        aberto = self.env["gz.recepcao.saida"]._gz_aberto(unidade, vinculo=titular)
        if not recusa and aberto:
            recusa = _("Já existe o termo %s desta família esperando a assinatura. Conclua ou "
                       "descarte antes.") % aberto.name
        cpf = self._gz_cpf_do_assinante(vinculo, primeiro)          # Q65
        recusa = recusa or cpf["recusa"]
        frases = [
            _("%(p)s sai da família de %(t)s e abre o próprio contrato, com a conta de luz no "
              "nome dele") % {"p": primeiro, "t": nome_titular},
            _("a saída não gasta vaga de substituição da família de %s") % nome_titular,
            _("o contrato novo feito até 30 dias depois da saída continua o %s (não recomeça)")
            % GLOSSARIO["prazo"],
            _("a mensalidade de %(t)s vai de %(a)s para %(d)s") % {
                "t": nome_titular, "a": _moeda_br(antes), "d": _moeda_br(max(0.0, antes - valor))},
        ]
        # Q56 (correção 1 da obra 0512): quem assina a saída é o PRÓPRIO dependente (o caminho do
        # "Sair do convênio (assinado por ele)"); o titular é avisado
        frases.append(_("quem assina o termo de saída é %(p)s, aqui, no papel (com documento com "
                        "foto); assinado, abra o Contrato novo") % {"p": primeiro})
        frases.append(_("%s é avisado da saída (não precisa concordar)") % nome_titular)
        return {"titular": nome_titular, "nome": nome_seguro(pessoa.name or ""),
                "primeiro": primeiro, "o_que_acontece": frases, "recusa": recusa,
                "pede_cpf": cpf["pede_cpf"]}

    @api.model
    def _gz_cpf_do_assinante(self, vinculo, primeiro):
        """Q65 (correção 2 da obra 0512): o termo assinado pelo PRÓPRIO dependente leva o CPF de
        quem assina (a regra é do `gz_contratos_clinica`, `_gz_termo_assinante`). A janela: sem
        CPF no cadastro, pede o CPF (e a foto do documento, a regra do "Completar CPF"); com um
        CPF incompleto ou errado, recusa e aponta o Editar contrato. {"pede_cpf", "recusa"}."""
        vat = vinculo.sudo().paciente_id.vat
        if cpf_valido(so_digitos(vat or "")):
            return {"pede_cpf": False, "recusa": ""}
        if so_digitos(vat or ""):
            return {"pede_cpf": False, "recusa": _(
                "O CPF de %s no cadastro está incompleto ou errado, e o termo leva o CPF de quem "
                "assina. Corrija pelo Editar contrato e volte aqui.") % primeiro}
        return {"pede_cpf": True, "recusa": ""}

    @api.model
    def _gz_virar_titular(self, ator, titular, vinculo, conferiu, codigo, cpf="", foto=b""):
        """Gera o termo de exclusão da FR14 para `vinculo`, assinado no papel pelo PRÓPRIO
        dependente (Q56, correção 1 da obra 0512: o mesmo caminho do "Sair do convênio (assinado
        por ele)", `_gz_termo_do_dependente`), marcado pelo servidor: na assinatura, a saída é
        `gz_sair_para_ser_titular` (O2C). Devolve {"ok", "repetido", "erro", "termo"} (o mesmo
        da FR14)."""
        unidade = ator.unidade

        def falta(janela):
            if conferiu != "1":
                return _("Marque que conferiu: a conta de luz nova está no nome de %s.") % \
                    janela["primeiro"]
            return ""

        def nota(janela, termo):
            return _("Virar titular: %(p)s sai da família de %(t)s para ter o próprio contrato "
                     "(não gasta vaga de substituição) e assina o termo %(n)s no papel. Conta de "
                     "luz no nome dele conferida por %(u)s; o titular é avisado quando a saída "
                     "for concluída.") % {"p": janela["nome"], "t": janela["titular"],
                                          "n": termo.name, "u": self.env.user.sudo().name or ""}
        return self._gz_termo_do_dependente(
            ator, titular, vinculo, codigo,
            janela=lambda: self._gz_janela_virar_titular(unidade, titular, vinculo),
            falta=falta, motivo=MOTIVO_VIRAR_TITULAR, marcas={"gz_rc_para_ser_titular": True},
            nota=nota, cpf=cpf, foto=foto)

    # ── Sair do convênio (assinado por ele) (Q49/Q49a, obra 0512) ───────
    @api.model
    def _gz_recusa_adulto(self, vinculo, acao=None):
        """O texto da recusa do NÚCLEO quando a pessoa deste vínculo não é adulta (sem data de
        nascimento ou com menos de 18 anos na data da unidade da regra), ou "". A regra é a de
        `_gz_exigir_titular_adulto` (gz_clinica): não é reimplementada aqui."""
        vinculo = vinculo.sudo()
        try:
            vinculo._gz_exigir_titular_adulto(
                vinculo.paciente_id, vinculo._gz_empresa_da_regra(),
                acao=acao or _("assinar a própria saída"))
        except UserError as recusa:
            return recusa.args[0] if recusa.args else str(recusa)
        return ""

    @api.model
    def _gz_janela_sair_proprio(self, unidade, titular, vinculo):
        """O que a tela "Sair do convênio (assinado por ele)" mostra — "O que vai acontecer" e a
        recusa (não adulto, bloqueio da saída, termo da família esperando assinatura)."""
        titular, vinculo = titular.sudo(), vinculo.sudo()
        pessoa = vinculo.paciente_id
        primeiro = primeiro_nome_seguro(pessoa.name or "") or nome_seguro(pessoa.name or "")
        nome_titular = nome_seguro(titular.paciente_id.name or "")
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        conta = Vinculo.gz_mensalidade_da_familia(titular.paciente_id, titular.convenio_id)
        valor = (titular.convenio_id.valor_dependente or 0.0)
        antes = conta.get("total") or 0.0
        recusa = self._gz_recusa_adulto(vinculo)
        if not recusa:
            recusa = vinculo._gz_recusa_saida()     # Q60: a recusa única do núcleo
        aberto = self.env["gz.recepcao.saida"]._gz_aberto(unidade, vinculo=titular)
        if not recusa and aberto:
            recusa = _("Já existe o termo %s desta família esperando a assinatura. Conclua ou "
                       "descarte antes.") % aberto.name
        cpf = self._gz_cpf_do_assinante(vinculo, primeiro)          # Q65
        recusa = recusa or cpf["recusa"]
        frases = [
            _("%(p)s sai da família de %(t)s; o contrato de %(t)s continua") % {
                "p": primeiro, "t": nome_titular},
            _("quem assina o termo de saída é %s, aqui, no papel (com documento com foto)")
            % primeiro,
            _("sem multa e sem gastar vaga de substituição da família"),
            _("%s é avisado da saída (não precisa concordar)") % nome_titular,
            _("a mensalidade de %(t)s vai de %(a)s para %(d)s") % {
                "t": nome_titular, "a": _moeda_br(antes), "d": _moeda_br(max(0.0, antes - valor))},
        ]
        return {"titular": nome_titular, "nome": nome_seguro(pessoa.name or ""),
                "primeiro": primeiro, "o_que_acontece": frases, "recusa": recusa,
                "pede_cpf": cpf["pede_cpf"]}

    @api.model
    def _gz_sair_proprio(self, ator, titular, vinculo, conferiu, codigo, cpf="", foto=b""):
        """Gera o termo de exclusão da FR14 que o PRÓPRIO dependente assina no papel, marcado pelo
        servidor: anexado o papel, a saída é `gz_sair_pelo_proprio` (núcleo). Não precisa do CPF
        do titular (a família vem da ficha). Devolve {"ok", "repetido", "erro", "termo"} (o
        mesmo da FR14). Q65: sem CPF no cadastro, `cpf` e `foto` (o documento) vêm da janela."""
        unidade = ator.unidade

        def falta(janela):
            if conferiu != "1":
                return _("Marque que conferiu o documento com foto de %s, que está aqui e pede a "
                         "própria saída.") % janela["primeiro"]
            return ""

        def nota(janela, termo):
            return _("Sair do convênio (assinado por ele): %(p)s pede a própria saída da família "
                     "de %(t)s e assina o termo %(n)s no papel. Termo gerado por %(u)s; o "
                     "titular é avisado quando a saída for concluída.") % {
                "p": janela["nome"], "t": janela["titular"], "n": termo.name,
                "u": self.env.user.sudo().name or ""}
        return self._gz_termo_do_dependente(
            ator, titular, vinculo, codigo,
            janela=lambda: self._gz_janela_sair_proprio(unidade, titular, vinculo),
            falta=falta, motivo=MOTIVO_PELO_PROPRIO, marcas={"gz_rc_pelo_proprio": True},
            nota=nota, cpf=cpf, foto=foto)

    @api.model
    def _gz_termo_do_dependente(self, ator, titular, vinculo, codigo, janela, falta, motivo,
                                marcas, nota, cpf="", foto=b""):
        """O termo de exclusão da FR14 que o PRÓPRIO dependente assina no papel — UM caminho para
        o "Sair do convênio (assinado por ele)" (Q49) e o "Virar titular" (Q56, correção 1 da
        obra 0512): o ato de uma vez só (`gz.recepcao.ato`), o teto por hora, a janela conferida de
        novo (recusa), o que falta marcar (`falta(janela)`), o termo assinado pelo dependente
        (`_gz_criar_do_titular(..., assina_dependente=True)`), as `marcas` do servidor (qual saída
        o papel faz), o documento e a nota. Q65 (correção 2 da obra 0512): sem CPF no cadastro
        (`janela()["pede_cpf"]`), o CPF e a foto do documento são gravados ANTES do termo, pelo
        "Completar CPF" (`_gz_gravar_cpf`) — no mesmo ponto de restauração: o termo recusado não
        deixa o CPF gravado. Devolve {"ok", "repetido", "erro", "termo"}."""
        Saida = self.env["gz.recepcao.saida"]
        Ato = self.env["gz.recepcao.ato"]
        Log = self.env["gz.recepcao.log"]
        vazio = self.env["gz.contrato"]
        unidade = ator.unidade
        if not Ato._gz_valido(codigo):
            return {"ok": False, "repetido": False, "termo": vazio,
                    "erro": _("Recarregue a página e tente de novo.")}
        if Log._gz_contar("saida_salvou") >= SAIDAS_POR_HORA:
            return {"ok": False, "repetido": False, "termo": vazio, "erro": TEXTO_TETO}
        try:
            with self.env.cr.savepoint():
                if not Ato._gz_marcar(codigo, "saida_salvou"):
                    return {"ok": True, "repetido": True, "erro": "", "termo": vazio}
                dados = janela()
                if dados["recusa"]:
                    raise UserError(dados["recusa"])
                erro = falta(dados)
                if erro:
                    raise UserError(erro)
                if dados.get("pede_cpf"):
                    self._gz_gravar_cpf(vinculo, cpf, foto, unidade)
                achado = dict(Saida._gz_dados_titular(unidade, "exclusao", titular.sudo()),
                              tipo="exclusao")
                termo = Saida._gz_criar_do_titular(unidade, achado, motivo, [vinculo.id],
                                                   assina_dependente=True)
                termo.sudo().with_context(gz_rc_vira_titular=MARCA).write(marcas)
                termo.sudo().action_gerar_documento()
                Saida._gz_nota(termo, nota(dados, termo))
                Log._gz_registrar("saida_salvou", empresa=unidade, campo=termo.name)
        except UserError as erro:
            from .acoes import texto_do_erro
            return {"ok": False, "repetido": False, "erro": texto_do_erro(erro), "termo": vazio}
        return {"ok": True, "repetido": False, "erro": "", "termo": termo}

    # ── Mudar de titular (P2 / S8; O2C) ────────────────────────────────
    @api.model
    def _gz_achar_novo_titular(self, unidade, cpf):
        """O vínculo ATIVO de TITULAR com este CPF num convênio desta unidade, ou vazio."""
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        digitos = so_digitos(cpf if isinstance(cpf, str) else "")
        if len(digitos) != 11 or not cpf_valido(digitos):
            return Vinculo
        formas = [digitos, "%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9], digitos[9:])]
        return Vinculo.search([
            ("paciente_id.vat", "in", formas), ("tipo_titularidade", "=", "titular"),
            ("ativo", "=", True),
            ("convenio_id.convenio_company_id", "in", [unidade.id, False])], limit=1)

    @api.model
    def _gz_janela_mudar_titular(self, unidade, titular, vinculo, cpf=""):
        """A tela "Mudar de titular": o CPF do novo titular e, achado, a prévia S8 do núcleo
        (`gz_mudar_titular_previa`, sem gravar)."""
        vinculo = vinculo.sudo()
        pessoa = vinculo.paciente_id
        janela = {"nome": nome_seguro(pessoa.name or ""),
                  "primeiro": primeiro_nome_seguro(pessoa.name or "") or nome_seguro(
                      pessoa.name or ""),
                  "titular": nome_seguro(titular.sudo().paciente_id.name or ""),
                  "novo": None, "previa": "", "recusa": ""}
        if not cpf:
            return janela
        novo = self._gz_achar_novo_titular(unidade, cpf)
        if not novo:
            janela["recusa"] = _("Não achamos um titular ativo com este CPF nesta unidade. "
                                 "Confira o número.")
            return janela
        previa = vinculo.gz_mudar_titular_previa(novo)
        janela.update({"novo": {"id": novo.id, "nome": nome_seguro(novo.paciente_id.name or "")},
                       "previa": previa.get("texto") or "", "recusa": previa.get("erro") or ""})
        return janela

    @api.model
    def _gz_mudar_titular(self, ator, titular, vinculo, cpf, presente, codigo):
        """Passa o dependente para a família do titular do CPF pelo núcleo (`gz_mudar_titular`),
        com o esqueleto dos atos da ficha. Devolve o resultado com "vinculo" (o vínculo novo) e
        "termo" (o termo de inclusão da família nova, ou vazio)."""
        def fazer():
            novo = self._gz_achar_novo_titular(ator.unidade, cpf)
            if not novo:
                raise UserError(_("Não achamos um titular ativo com este CPF nesta unidade."))
            if presente != "1":
                raise UserError(_("Marque que conferiu o documento com foto do novo titular e "
                                  "que ele concorda em receber %s.") % primeiro_nome_seguro(
                                      vinculo.paciente_id.name or ""))
            self.env["gz.recepcao.editar"]._gz_travar_vinculo(novo)
            entra = vinculo.sudo().gz_mudar_titular(novo, motivo=_("Pelo balcão."))
            # o termo da família nova que leva a pessoa (o NOVO titular assina) nasce pelos gatilhos
            # de sempre do vínculo (`gz_contratos_clinica`), com o envio automático ligado: o de
            # inclusão ou, se o termo de adesão do novo titular ainda está na fila, esse mesmo
            # ("família nova recebe um termo só", `_gz_termo_criar`)
            termo = self.env["gz.contrato"].sudo().search([
                ("dependente_vinculo_ids", "in", entra.ids),
                ("efeito", "in", ("inclusao", "adesao"))], order="id desc", limit=1)
            return {"vinculo": entra, "termo": termo}
        return self._gz_ato(ator, titular, None, "mudou_titular", codigo, fazer)


class GzContratoViraTitular(models.Model):
    """O termo de exclusão da FR14 que tira o dependente para ele VIRAR TITULAR (na assinatura, a
    saída do núcleo `gz_sair_para_ser_titular`, O2C D4b/D4c) ou que ELE MESMO assina para sair
    (Q49: `gz_sair_pelo_proprio`). As marcas são só do servidor."""
    _inherit = "gz.contrato"

    gz_rc_para_ser_titular = fields.Boolean(
        "Saída para virar titular", readonly=True, copy=False,
        help="O dependente deste termo sai para ter o próprio contrato (\"Virar titular\" no "
             "balcão): a saída não gasta vaga de substituição da família e o contrato novo feito "
             "até 30 dias depois continua o prazo para uso do desconto.")
    gz_rc_pelo_proprio = fields.Boolean(
        "Saída assinada pelo próprio dependente", readonly=True, copy=False,
        help="O dependente adulto deste termo pediu a própria saída e assina o termo (\"Sair do "
             "convênio (assinado por ele)\" no balcão): sem multa, sem gastar vaga de "
             "substituição da família; o titular é avisado.")

    def _gz_rc_vira_titular_so_do_servidor(self, vals_list):
        campos = set().union(*[set(v) for v in vals_list])
        if campos & {"gz_rc_para_ser_titular", "gz_rc_pelo_proprio"} \
                and self.env.context.get("gz_rc_vira_titular") is not MARCA:
            raise UserError(_("A saída para virar titular ou assinada pelo próprio dependente é "
                              "marcada só pelo sistema."))

    @api.model_create_multi
    def create(self, vals_list):
        self._gz_rc_vira_titular_so_do_servidor(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        self._gz_rc_vira_titular_so_do_servidor([vals])
        return super().write(vals)

    @api.model
    def default_get(self, campos):
        return super().default_get([c for c in campos if c not in (
            "gz_rc_para_ser_titular", "gz_rc_pelo_proprio")])

    # ── Q49: quem assina no papel é o próprio dependente ───────────────
    def _gz_rc_saida_assinante(self):
        termo = self.sudo()
        # Q56 (correção 1 da obra 0512): o "Virar titular" também é assinado pelo dependente
        if not (termo.gz_rc_pelo_proprio or termo.gz_rc_para_ser_titular):
            return super()._gz_rc_saida_assinante()
        pessoa = termo.parte_ids.filtered(lambda p: p.papel == "contratante")[:1].partner_id \
            or termo.dependente_vinculo_ids[:1].paciente_id
        # Q54 (correção 1, ajuste 2): o pedido "Eu, …, peço a minha saída" tem UMA fonte — o texto
        # do termo (`modelo_termo_exclusao_pelo_proprio`, impresso junto com esta folha); a folha
        # só diz quem assina
        return (_("Dependente que pede a própria saída"), pessoa.name or "",
                so_digitos(pessoa.vat or ""), True)

    def _gz_rc_exigir_adulto_pelo_proprio(self):
        """Q49: na conferência antes do papel virar prova, a pessoa ainda é adulta (a regra do
        núcleo; quem já saiu não conta)."""
        for dependente in self.sudo()._gz_rc_saem():
            dependente._gz_exigir_titular_adulto(
                dependente.paciente_id, dependente._gz_empresa_da_regra(),
                acao=_("assinar a própria saída"))

    def _gz_validar_efeito_exclusao(self):
        resultado = super()._gz_validar_efeito_exclusao()
        termo = self.sudo()
        if termo.gz_rc_pelo_proprio or termo.gz_rc_para_ser_titular:
            self._gz_rc_exigir_adulto_pelo_proprio()
        return resultado

    def _gz_efeito_exclusao(self):
        termo = self.sudo()
        if termo.gz_rc_pelo_proprio and termo.gz_rc_exclusao_motivo:
            termo._gz_rc_conferir_exclusao()
            saem = termo._gz_rc_saem()
            motivo = _("Termo de exclusão %s assinado pelo próprio dependente.") % termo.name
            for dependente in saem:
                # a regra e o aviso ao titular são do núcleo (Q49): não reimplementados aqui
                dependente.gz_sair_pelo_proprio(motivo=motivo)
            resultado = super()._gz_efeito_exclusao()
            termo._gz_rc_avisar_cooperativa_exclusao(saem)
            if termo.gz_rc_saida == "exclusao":
                saiu = saem.filtered(lambda v: not v.ativo)
                termo.write({"gz_rc_saida_resultado": _(
                    "Saída a pedido próprio, assinada pelo dependente: %s. O titular foi "
                    "avisado.") % (", ".join(p.name for p in saiu.paciente_id if p.name) or "-")})
            return resultado
        if not (termo.gz_rc_para_ser_titular and termo.gz_rc_exclusao_motivo):
            return super()._gz_efeito_exclusao()
        termo._gz_rc_conferir_exclusao()
        saem = termo._gz_rc_saem()
        motivo = _("Termo de exclusão %s assinado pelo próprio dependente.") % termo.name
        for dependente in saem:
            dependente.with_context(gz_termos_desligados=MARCA).gz_sair_para_ser_titular(
                motivo=motivo)
        # o resto do efeito de sempre (a nota do termo); quem saiu já não está ativo, então a
        # saída comum não roda de novo — o lembrete da cooperativa e o resultado vão aqui
        resultado = super()._gz_efeito_exclusao()
        termo._gz_rc_avisar_cooperativa_exclusao(saem)
        if termo.gz_rc_saida == "exclusao":
            saiu = saem.filtered(lambda v: not v.ativo)
            termo.write({"gz_rc_saida_resultado": _(
                "Dependente(s) excluído(s) para virar titular: %s. Abra o Contrato novo.") % (
                ", ".join(p.name for p in saiu.paciente_id if p.name) or "-")})
        return resultado


class GzRecepcaoEditarRecorte(models.AbstractModel):
    """O "Editar contrato" recortado pela intenção (veto do comprador leigo: a MESMA tela, cortada
    em partes recolhidas, só a escolhida aberta) — decidido aqui, no servidor."""
    _inherit = "gz.recepcao.editar"

    @api.model
    def _gz_recorte(self, vinculo, intencao, form, erro="", novos=None, existentes=None):
        """{"intencao", "titulo", "sub", "partes": {parte: "dentro"|"fora"}} ou {} (sem
        intenção: a tela inteira, como sempre). Nunca recolhe: a parte com um campo obrigatório
        vazio (o navegador não enviaria), a que tem o que a pessoa já mexeu (dependente marcado
        para sair, alguém para incluir) e, com erro, as partes com o que foi digitado."""
        if intencao not in INTENCOES:
            return {}
        abertas = set(PARTES_POR_INTENCAO[intencao])
        titular = (form or {}).get("titular") or {}
        if any(not titular.get(campo) for campo in OBRIGATORIOS_DADOS):
            abertas.add("dados")
        if any(item.get("sai") for item in (existentes or []) if isinstance(item, dict)) \
                or any(d.get("sai") for d in (form or {}).get("dependentes") or []):
            abertas.add("familia")
        if [n for n in (novos or []) if isinstance(n, dict) and any(n.values())]:
            abertas.add("incluir")
        if erro:
            abertas.update(("familia", "incluir", "dados"))
        titulo, sub = TITULOS_INTENCAO[intencao]
        return {"intencao": intencao, "titulo": titulo, "sub": sub,
                "partes": {parte: "dentro" if parte in abertas else "fora"
                           for parte in ("familia", "incluir", "dados")},
                "ficha_url": "%s/familia/%d" % (AREA, vinculo.id)}


def proibidos_em(texto):
    """Os termos proibidos (glossário) que aparecem em `texto`."""
    return [termo for termo in PROIBIDOS if termo in (texto or "")]
