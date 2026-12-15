# -*- coding: utf-8 -*-
"""Onda 4 · O4B (25/11/2026): as duas portas a partir da PESSOA no balcão.

**Voltar a ser associado** (`gz.recepcao.voltar`; plano §6 onda 4, UX-6, D5 revista, padrão 0):
a recepção digita o CPF (ou abre a ficha do titular encerrado) e o balcão acha o cadastro — também o
ARQUIVADO (quem sai do convênio é arquivado, `gz_clinica/models/arquivamento.py`). A tela já vem
preenchida (nome, CPF, nascimento e contato do cadastro; endereço, UC e convênio do último contrato)
e mostra, antes de enviar:

* "O que vai acontecer": é contrato NOVO (prazos e permanência recomeçam, vale o plano de hoje), o
  termo de adesão vai para assinar;
* a multa do contrato anterior ainda em aberto, SÓ INFORMATIVA (D5 revista, dono 24/11 19:09: a
  volta conclui na hora; a multa vai à fila "a conferir" do gestor — `gz_clinica`,
  `_gz_registrar_multa_em_aberto`);
* os dependentes do contrato anterior, para a recepção marcar quem volta junto. Cada um entra pelo
  caminho de sempre da inclusão (linha do pedido → aguardando → aprovação), sem quarentena (padrão 0).

O envio é o "Contrato novo" de sempre (`gz.recepcao.contrato._gz_criar`): o pedido nasce ligado ao
cadastro que existe (`gz_clinica_adesao`, `_gz_pedido_novo`: o arquivado também conta pela
recepção) e a aprovação cria a LINHA NOVA rotulada "Readesão" (C8, O2D). Os dados de identidade
(nome, CPF, nascimento, celular do cadastro) vêm do servidor, nunca do formulário.

**Cancelar o contrato a partir da pessoa** (`gz.recepcao.saida._gz_o4b_cancelar`; UX-1, S2): da
ficha da família, a tela da saída abre já no cancelamento DESTE titular — sem menu, cartão e CPF —
com a família, a multa (ou o motivo de não ter), as consultas marcadas (manter particular ou
desmarcar) e o que fica encerrado, numa janela "O que vai acontecer" calculada aqui. O resto é o
fluxo da FR14 (termo, papel, código da folha — `o4b_papel.py`).
"""
import pytz

from odoo import _, api, fields, models

from odoo.addons.gz_clinica_adesao.models.adesao import PARENTESCO, cpf_valido, so_digitos
from odoo.addons.gz_clinica_adesao.models.higiene import nome_seguro, primeiro_nome_seguro
from odoo.addons.gz_clinica_adesao.models.lembretes_recepcao import fez_18_em

from .consultas import celular_formatado, cpf_formatado
from .contrato_dependentes import TEXTO_OUTRA_UNIDADE

AREA = "/recepcao/contratos"
CAMPOS_ENDERECO = ("cep", "endereco", "numero", "complemento", "bairro", "cidade", "uf", "uc")
PARENTESCOS = dict(PARENTESCO)
TEXTO_SEM_CADASTRO = ("Não achamos cadastro com este CPF. Se a pessoa nunca foi associada, use "
                      "\"Contrato novo\".")
TEXTO_SEM_CONTRATO = ("Este CPF não tem contrato encerrado de titular nesta unidade. Para um "
                      "contrato pela primeira vez, use \"Contrato novo\".")
TEXTO_ATIVO = ("%s já é titular com contrato ativo nesta unidade: abra a ficha da família (busca "
               "do topo) para incluir, tirar ou atualizar.")
TEXTO_DEPENDENTE = ("Este CPF é de um dependente ativo de outra família. Para ter contrato próprio, "
                    "use \"Virar titular\" na ficha dessa família.")
TEXTO_FALECIDO = "O cadastro deste CPF está marcado como falecido: não há contrato novo."
TEXTO_EM_CURSO = ("Este CPF já tem um pedido em andamento (%s). Abra o pedido pela busca em vez de "
                  "fazer outro.")


def _texto(valor, limite=200):
    return valor.strip()[:limite] if isinstance(valor, str) else ""


class GzRecepcaoFamiliaO4b(models.AbstractModel):
    _inherit = "gz.recepcao.familia"

    @api.model
    def _gz_o4b_cartoes(self, unidade, titular):
        """{"voltar_url", "cancelar_url"} — os endereços dos dois cartões que esta frente entrega
        (vazio = o cartão some): "Cancelar o contrato" para o titular ativo; "Voltar a ser
        associado" para o titular encerrado que pode voltar (`gz.recepcao.voltar._gz_impedimento`
        sem impedimento)."""
        titular = titular.sudo()
        vazio = {"voltar_url": "", "cancelar_url": ""}
        if not titular or titular.tipo_titularidade != "titular":
            return vazio
        if titular.ativo:
            return dict(vazio, cancelar_url="%s/familia/%d/cancelar" % (AREA, titular.id))
        if titular.aguardando_aprovacao:
            return vazio
        if not self.env["gz.recepcao.voltar"]._gz_impedimento(unidade, titular):
            return dict(vazio, voltar_url="%s/familia/%d/voltar" % (AREA, titular.id))
        return vazio

    @api.model
    def _gz_ficha(self, unidade, titular, destaque_id=None, todos=False):
        ficha = super()._gz_ficha(unidade, titular, destaque_id=destaque_id, todos=todos)
        ficha["o4b"] = self._gz_o4b_cartoes(unidade, titular)
        return ficha


class GzRecepcaoVoltar(models.AbstractModel):
    _name = "gz.recepcao.voltar"
    _description = "Gestão de Contratos: voltar a ser associado (só pelo servidor)"

    # ── achar ──────────────────────────────────────────────────────────
    @api.model
    def _gz_cadastro_por_cpf(self, cpf):
        """O PACIENTE com estes dígitos de CPF, ativo ou ARQUIVADO (o CPF de paciente é único no
        `gz_clinica`), ou vazio."""
        Partner = self.env["res.partner"].sudo().with_context(active_test=False)
        digitos = so_digitos(cpf)
        if len(digitos) != 11:
            return Partner.browse()
        Partner.flush_model(["vat", "is_paciente", "is_company", "active"])
        self.env.cr.execute("""
            SELECT id FROM res_partner
             WHERE is_paciente = TRUE AND COALESCE(is_company, FALSE) = FALSE AND vat IS NOT NULL
               AND regexp_replace(vat, '\\D', '', 'g') = %s
             ORDER BY active DESC, id LIMIT 1""", (digitos,))
        linha = self.env.cr.fetchone()
        return Partner.browse(linha[0]) if linha else Partner.browse()

    @api.model
    def _gz_convenios(self, unidade):
        return self.env["gz.recepcao.contrato"]._gz_convenios(unidade)

    @api.model
    def _gz_ultimo_contrato(self, unidade, pessoa):
        """A última linha de TITULAR encerrada desta pessoa num convênio da unidade (o contrato que
        volta), ou vazio."""
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        if not pessoa:
            return Vinculo.browse()
        return Vinculo.search([
            ("paciente_id", "=", pessoa.id), ("tipo_titularidade", "=", "titular"),
            ("convenio_id", "in", self._gz_convenios(unidade).ids), ("ativo", "=", False),
            ("aguardando_aprovacao", "=", False)], order="id desc", limit=1)

    @api.model
    def _gz_achar(self, unidade, cpf):
        """{"erro", "titular"} pela busca do CPF (nada gravado)."""
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        digitos = so_digitos(cpf if isinstance(cpf, str) else "")
        if len(digitos) != 11 or not cpf_valido(digitos):
            return {"erro": _("Digite o CPF completo e válido (11 números)."), "titular": Vinculo}
        pessoa = self._gz_cadastro_por_cpf(digitos)
        if not pessoa:
            return {"erro": TEXTO_SEM_CADASTRO, "titular": Vinculo}
        if not self.env["gz.recepcao.contrato"]._gz_cadastro_da_unidade(pessoa, unidade):
            return {"erro": TEXTO_OUTRA_UNIDADE, "titular": Vinculo}
        titular = self._gz_ultimo_contrato(unidade, pessoa)
        if not titular:
            ativo = Vinculo.search([("paciente_id", "=", pessoa.id), ("ativo", "=", True),
                                    ("tipo_titularidade", "=", "titular")], limit=1)
            return {"erro": TEXTO_ATIVO % nome_seguro(pessoa.name or "") if ativo
                    else TEXTO_SEM_CONTRATO, "titular": Vinculo}
        impedimento = self._gz_impedimento(unidade, titular)
        return {"erro": impedimento, "titular": Vinculo.browse() if impedimento else titular}

    @api.model
    def _gz_impedimento(self, unidade, titular):
        """"" (pode voltar) ou a frase do que fazer. Só o que IMPEDE um contrato novo: titular ativo
        no convênio, dependente ativo de outra família, falecido, pedido em andamento. A multa
        antiga NÃO impede (D5 revista)."""
        titular = titular.sudo()
        pessoa = titular.paciente_id
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        if not pessoa or titular.ativo or titular.tipo_titularidade != "titular":
            return _("Este contrato não está encerrado.")
        if pessoa.falecido:
            return TEXTO_FALECIDO
        if Vinculo.search_count([("paciente_id", "=", pessoa.id), ("ativo", "=", True),
                                 ("convenio_id", "=", titular.convenio_id.id),
                                 ("tipo_titularidade", "=", "titular")]):
            return TEXTO_ATIVO % nome_seguro(pessoa.name or "")
        if pessoa.gz_titular_familia_id:
            return TEXTO_DEPENDENTE
        if titular != self._gz_ultimo_contrato(unidade, pessoa):
            return _("Há um contrato mais recente desta pessoa: abra a ficha dele.")
        aberto = self.env["gz.clinica.adesao"]._gz_em_curso(cpf=so_digitos(pessoa.vat or ""))
        if aberto:
            return TEXTO_OUTRA_UNIDADE if aberto.company_id != unidade \
                else TEXTO_EM_CURSO % aberto.name
        return ""

    # ── o formulário pré-preenchido ────────────────────────────────────
    @api.model
    def _gz_ultimo_pedido(self, pessoa):
        return self.env["gz.clinica.adesao"].sudo().search(
            [("titular_id", "=", pessoa.id), ("tipo", "=", "cadastro"),
             ("estado", "=", "concluida")], order="id desc", limit=1)

    @api.model
    def _gz_dados(self, unidade, titular):
        """Os campos do titular (o formulário): identidade e celular do CADASTRO, endereço do
        último pedido (ou do cadastro), UC e convênio do último contrato."""
        titular = titular.sudo()
        pessoa = titular.paciente_id
        pedido = self._gz_ultimo_pedido(pessoa)
        convenios = self._gz_convenios(unidade)
        dados = {
            "nome": pessoa.name or "", "cpf": cpf_formatado(pessoa.vat or ""),
            "nascimento": pessoa.data_nascimento.isoformat() if pessoa.data_nascimento else "",
            "sexo": pedido.t_sexo or pessoa.sexo or "",
            "celular": celular_formatado(pessoa.phone or ""),
            "email": pessoa.email or pedido.t_email or "",
            "convenio": str(titular.convenio_id.id) if titular.convenio_id in convenios else "",
            "uc": titular.uc_id.numero or titular.numero_identificacao or pedido.t_uc or "",
            "tipo_documento": pedido.tipo_documento or "",
        }
        if pedido:
            dados.update({"cep": pedido.t_cep or "", "endereco": pedido.t_endereco or "",
                          "numero": pedido.t_numero or "", "complemento": pedido.t_complemento or "",
                          "bairro": pedido.t_bairro or "", "cidade": pedido.t_cidade or "",
                          "uf": pedido.t_uf or ""})
        else:
            dados.update({"cep": pessoa.zip or "", "endereco": pessoa.street or "", "numero": "",
                          "complemento": pessoa.street2 or "", "bairro": "",
                          "cidade": pessoa.city or "", "uf": pessoa.state_id.code or ""})
        return dados

    @api.model
    def _gz_saida_de(self, vinculo):
        return self.env["gz.recepcao.consulta"].sudo()._gz_inativo_desde(vinculo)

    @api.model
    def _gz_dependentes_antigos(self, unidade, titular):
        """Os dependentes do contrato anterior: [{"id", "nome", "nascimento", "cpf", "tem_cpf",
        "parentesco", "nome_mae", "nome_pai", "pode", "motivo", "marcado", "saida"}]. Marcado de
        início quem saiu JUNTO com o cancelamento (a cascata); quem saiu antes vem desmarcado.
        Quem não pode voltar por aqui (já está em outra família, titular ativo, falecido) aparece
        com o motivo, sem a caixa."""
        titular = titular.sudo()
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        hoje = unidade._gz_hoje()
        fim = self._gz_saida_de(titular)
        vistos, itens = set(), []
        for vinculo in Vinculo.search([
                ("titular_id", "=", titular.paciente_id.id),
                ("convenio_id", "=", titular.convenio_id.id),
                ("tipo_titularidade", "=", "dependente"), ("ativo", "=", False)],
                order="id desc"):
            pessoa = vinculo.paciente_id
            if not pessoa or pessoa.id in vistos or vinculo.aguardando_aprovacao:
                continue
            vistos.add(pessoa.id)
            saida = self._gz_saida_de(vinculo)
            if not saida and not vinculo._gz_tem_contrato_anterior():
                continue  # nunca chegou a entrar (pedido encerrado): não é "dependente antigo"
            motivo = ""
            if pessoa.falecido:
                motivo = _("falecido")
            elif pessoa.gz_titular_familia_id:
                motivo = _("já é dependente de outra família")
            elif Vinculo.search_count([("paciente_id", "=", pessoa.id), ("ativo", "=", True)]):
                motivo = _("tem contrato ativo")
            # saiu junto com o cancelamento (a cascata, no mesmo dia ou sem data de saída própria)
            junto = not saida or not fim or saida.date() >= fim.date()
            nascimento = pessoa.data_nascimento
            itens.append({
                "id": vinculo.id, "nome": nome_seguro(pessoa.name or ""),
                "primeiro": primeiro_nome_seguro(pessoa.name or ""),
                "nascimento": nascimento.isoformat() if nascimento else "",
                "cpf": cpf_formatado(pessoa.vat or ""), "tem_cpf": bool(so_digitos(pessoa.vat or "")),
                "maior": bool(nascimento and fez_18_em(nascimento) <= hoje),
                "parentesco": vinculo._gz_parentesco() or "outro",
                "parentesco_texto": PARENTESCOS.get(vinculo._gz_parentesco() or "outro", ""),
                "nome_mae": pessoa.gz_nome_mae or "", "nome_pai": pessoa.gz_nome_pai or "",
                "pode": not motivo, "motivo": motivo, "marcado": not motivo and junto,
                "saida": saida.strftime("%d/%m/%Y") if saida else ""})
        return list(reversed(itens))

    @api.model
    def _gz_multas(self, titular):
        """As frases da multa do contrato anterior em aberto (só informam)."""
        titular = titular.sudo()
        return [p["texto"] for p in self.env["gz.clinica.paciente.convenio"].sudo()
                .gz_multas_em_aberto(titular.paciente_id, titular.convenio_id)]

    @api.model
    def _gz_o_que_acontece(self, unidade, titular, multas, dependentes):
        titular = titular.sudo()
        pessoa = titular.paciente_id
        plano = self.env["gz.clinica.plano.comercial"].sudo().gz_vigente(
            titular.convenio_id, unidade._gz_hoje())
        frases = [_("%(n)s volta como associado com um contrato NOVO: o prazo para uso do desconto, a "
                    "permanência e a taxa contam de novo, pelo plano de hoje%(p)s.") % {
            "n": nome_seguro(pessoa.name or ""),
            "p": (" (%s)" % plano.name) if plano else ""},
            _("O termo de adesão vai para %s assinar (no celular, ou em papel aqui).")
            % (primeiro_nome_seguro(pessoa.name or "") or _("a pessoa")),
            _("Os dependentes marcados abaixo entram junto, cada um como inclusão no contrato "
              "novo."),
            _("O contrato anterior continua no histórico, com o termo assinado dele.")]
        if multas:
            frases.append(_("Há multa do contrato anterior em aberto: o gestor da unidade trata à "
                            "parte (quitada, parcelada ou perdoada). A volta não depende dela."))
        return frases

    @api.model
    def _gz_form(self, unidade, titular):
        multas = self._gz_multas(titular)
        dependentes = self._gz_dependentes_antigos(unidade, titular)
        pessoa = titular.sudo().paciente_id
        dados = self._gz_dados(unidade, titular)
        return {
            "id": titular.id, "nome": nome_seguro(pessoa.name or ""),
            "primeiro": primeiro_nome_seguro(pessoa.name or ""),
            "cpf": dados["cpf"], "nascimento_texto": pessoa.data_nascimento.strftime("%d/%m/%Y")
            if pessoa.data_nascimento else "",
            "sem_nascimento": not pessoa.data_nascimento,
            "celular_do_cadastro": bool(dados["celular"]),
            "convenio_texto": titular.convenio_id._gz_adesao_nome_publico()
            or titular.convenio_id.name or "",
            "saiu_em": (self._gz_saida_de(titular) or False) and
            self._gz_saida_de(titular).strftime("%d/%m/%Y"),
            "dados": dados, "dependentes": dependentes, "multas": multas,
            "o_que_acontece": self._gz_o_que_acontece(unidade, titular, multas, dependentes),
            "acao": "%s/familia/%d/voltar" % (AREA, titular.id),
            "ficha_url": "%s/familia/%d" % (AREA, titular.id),
        }

    # ── enviar ─────────────────────────────────────────────────────────
    @api.model
    def _gz_enviar(self, ator, titular, formulario, escolhidos, por_dependente, novos, fotos,
                   codigo, papel=False):
        """{"ok", "repetido", "erro", "pedido"} — o "Contrato novo" de sempre, com a identidade do
        cadastro e os dependentes antigos marcados (`escolhidos`: ids de vínculo) com os dados do
        cadastro (o formulário só completa o que falta: nascimento, CPF, filiação, parentesco)."""
        unidade = ator.unidade
        titular = titular.sudo()
        impedimento = self._gz_impedimento(unidade, titular)
        if impedimento:
            return {"ok": False, "repetido": False, "erro": impedimento}
        pessoa = titular.paciente_id
        prontos = self._gz_dados(unidade, titular)
        dados = {campo: _texto(formulario.get(campo)) for campo in
                 ("sexo", "email", "tipo_documento", "motivo_email") + CAMPOS_ENDERECO}
        convenio = _texto(formulario.get("convenio"), 12)
        dados.update(nome=pessoa.name or "", cpf=so_digitos(pessoa.vat or ""),
                     nascimento=prontos["nascimento"] or _texto(formulario.get("nascimento"), 10))
        celular = prontos["celular"] or _texto(formulario.get("celular"), 30)
        sem_email = formulario.get("sem_email") == "1"
        permitidos = {d["id"]: d for d in self._gz_dependentes_antigos(unidade, titular)
                      if d["pode"]}
        dependentes = []
        for vinculo_id in escolhidos:
            antigo = permitidos.get(vinculo_id)
            if not antigo:
                continue
            extra = por_dependente.get(vinculo_id) or {}
            dependentes.append({
                "nome": antigo["nome"],
                "data_nascimento": antigo["nascimento"] or _texto(extra.get("nascimento"), 10),
                "cpf": antigo["cpf"] or _texto(extra.get("cpf"), 20),
                "parentesco": extra.get("parentesco") if extra.get("parentesco") in PARENTESCOS
                else antigo["parentesco"],
                "nome_mae": _texto(extra.get("nome_mae"), 120) or antigo["nome_mae"],
                "nome_pai": _texto(extra.get("nome_pai"), 120) or antigo["nome_pai"]})
        dependentes += [d for d in (novos or []) if isinstance(d, dict)]
        titular_dados = {chave: dados.get(chave, "") for chave in (
            "nome", "nascimento", "sexo", "email", "cep", "endereco", "numero", "complemento",
            "bairro", "cidade", "uf", "uc", "tipo_documento")}
        if sem_email:
            titular_dados["email"] = ""
        try:
            convenio_id = int(convenio) if convenio.isdigit() else 0
        except ValueError:
            convenio_id = 0
        return self.env["gz.recepcao.contrato"]._gz_criar(
            ator, convenio_id, dados["cpf"], celular, titular_dados,
            dados["motivo_email"] if sem_email else None, dependentes, fotos, codigo, papel=papel)


class GzRecepcaoSaidaO4b(models.AbstractModel):
    _inherit = "gz.recepcao.saida"

    @api.model
    def _gz_o4b_cancelar(self, unidade, titular):
        """(v, achado, o4b) da tela da saída aberta no cancelamento DESTE titular (ativo): o que a
        busca pelo CPF montaria, mais a janela "O que vai acontecer" (S2) e a frase do botão com o
        NOME e quantos saem."""
        titular = titular.sudo()
        cpf = so_digitos(titular.paciente_id.vat or "")
        v = {"tipo": "cancelamento", "cpf": cpf}
        base = {"erro": "", "tipo": "cancelamento", "cpf": cpf}
        achado = dict(base, **self._gz_dados_titular(unidade, "cancelamento", titular))
        nome = nome_seguro(titular.paciente_id.name or "")
        deps = [d["nome"] for d in achado.get("dependentes") or []]
        frases = [_("O contrato de %s encerra quando o papel assinado for anexado (na hora, sem "
                    "espera).") % nome]
        if deps:
            frases.append(_("Saem junto e perdem o desconto: %s. Eles ficam livres para entrar "
                            "como dependentes de outro titular ou virar titulares.") % ", ".join(deps))
        else:
            frases.append(_("Nenhum dependente ativo sai junto."))
        if achado.get("isenta"):
            frases.append(_("Sem multa: dentro dos 7 dias da assinatura (até %s).")
                          % (achado.get("prazo_texto") or ""))
        elif achado.get("multa"):
            frases.append(_("Multa por saída antecipada: R$ %(v)s (%(m)s mês(es) restante(s) da "
                            "permanência), cobrada à parte, nunca na conta de luz.") % {
                "v": achado.get("multa_texto"), "m": achado.get("meses")})
        else:
            porque = titular.gz_previa_cancelamento(
                data=self._gz_dia(unidade, achado.get("pedido_em"))).get("sem_multa_porque")
            frases.append(_("Sem multa: %s.") % (porque or _("a permanência mínima já foi cumprida")))
        consultas = achado.get("consultas") or []
        if consultas:
            frases.append(_("%s consulta(s) já marcada(s): continuam como particular; marque abaixo "
                            "as que a família quer desmarcar.") % len(consultas))
        if achado.get("abertos"):
            frases.append(_("Fica encerrado junto: %s.") % "; ".join(achado["abertos"]))
        frases.append(_("Depois de anexado o papel, avise a cooperativa (o lembrete aparece)."))
        mais = len(deps)
        confirmar = _("Cancelar o contrato de %(n)s e de mais %(m)s pessoa(s)") % {
            "n": nome, "m": mais} if mais else _("Cancelar o contrato de %s") % nome
        o4b = {"o_que_acontece": frases, "confirmar": confirmar,
               "ficha_url": "%s/familia/%d" % (AREA, titular.id)}
        return v, achado, o4b

    @api.model
    def _gz_dia(self, unidade, momento):
        momento = momento or fields.Datetime.now()
        return pytz.utc.localize(momento).astimezone(self._gz_fuso(unidade)).date()
