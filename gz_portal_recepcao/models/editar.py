# -*- coding: utf-8 -*-
"""**Editar contrato** (F15; D-R4; A4) — para quem JÁ tem contrato assinado no sistema novo (em
"Resolvidos" e no resultado da BUSCAR): o mesmo formulário do Contrato de Dependentes, preenchido,
para INCLUIR dependentes ou REVISAR dados (o CPF e o celular do titular travados).

O que o servidor faz com o que mudou (DECISÃO registrada nas notas do R3):

* **só dependentes novos** → o pedido de INCLUSÃO de sempre (o termo de inclusão que já existe;
  `_gz_pedido_novo` + `_gz_incluir`, como o Contrato de Dependentes de um titular ativo): a pessoa
  assina e a recepção confere e aprova (A9);
* **dados revisados** (nome, nascimento, e-mail e endereço do titular; nome, nascimento, CPF por
  idade e filiação dos dependentes ativos) → o **TERMO ADITIVO** (`gz_contratos_clinica`): o
  contrato atual vale até o titular assinar; assinado, o efeito do `gz_clinica` aplica os dados
  (`gz_aplicar_aditivo`) — plano, adesão, permanência, multa e aceite NÃO mudam. O pedido do aditivo
  sozinho se encerra na assinatura (nada a conferir: ninguém entra na família);
* os dois → um pedido só, com os dois termos (a pessoa assina de uma vez; a inclusão vai à
  conferência).

R4 (FR4) acrescenta ao mesmo formulário:

* **a troca de UC** (F5, A4): a UC nova exige a foto da conta de luz NOVA no nome do titular (e a
  confirmação "a conta nova está no nome do titular", F4); entra no ADITIVO (bloco `uc`), e o efeito
  do `gz_clinica` passa a família inteira para a UC nova na assinatura — sem multa e sem reiniciar
  a permanência. A UC que já é de outra família (ou de outro pedido aberto) é recusada com "fale
  com o gestor". Assinado: o LEMBRETE manual "avise a cooperativa" aparece na área até a
  recepcionista marcar "Já avisei" (R4c; `editar_r4.py`, `lembrete_cooperativa.py`);
* **a exclusão de dependente**: só quando o `gz_clinica` não cobra multa nem há permanência
  pendente PARA AQUELE dependente (o núcleo responde com a recusa pronta, `_gz_recusa_saida`: a
  mesma frase em todo canal, RA-1/Q60); o termo de exclusão que já existe (`gz_contratos_clinica`)
  vai ao titular, e a saída acontece quando ele assina (`editar_r4.py`). Com multa ou permanência,
  a área não exclui e mostra a frase do núcleo ("… Procure o gestor da unidade.").

O pedido do aditivo (ou só da exclusão) não cria lead no CRM (não é venda); a inclusão cria, como o
fluxo normal (D-R2).

Concorrência: o vínculo do titular é TRAVADO (e tocado) no começo do ato — duas recepcionistas
editando o mesmo contrato ao mesmo tempo: a segunda espera, o PostgreSQL recusa ("could not
serialize"), o Odoo repete a requisição e ela encontra o pedido aberto da primeira.
"""
import hashlib
import json
import re

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

from odoo.addons.gz_clinica.models.alteracao_regra import normal
# a frase da versão que mudou é a do núcleo (obra ARQ F3: a cópia daqui saiu)
from odoo.addons.gz_clinica.models.familia_frases import TEXTO_MUDOU_CONTRATO, texto_resultado
from odoo.addons.gz_clinica_adesao.models.adesao import TERMO_FORA, celular_do_cadastro, \
    so_digitos
from odoo.addons.gz_clinica_adesao.models.cadastro import CANAL_EQUIPE, SEM_EMAIL_MOTIVO_MAX
from odoo.addons.gz_clinica_adesao.models.edicao import ESTADOS_ABERTOS, LINHAS_DO_PEDIDO
from odoo.addons.gz_clinica_adesao.models.higiene import primeiro_nome_seguro
from odoo.addons.gz_clinica_adesao.models.mensagens import ESPERA_TRAVA_PEDIDO, \
    ESTADOS_ENVIO_ABERTOS

from .contrato_dependentes import CONTRATOS_POR_HORA, TEXTO_OUTRA_UNIDADE
from .correcao import formatar

UC_DIGITOS_MINIMO, UC_DIGITOS_MAXIMO = 4, 20
UC_FORMATO = re.compile(r"[0-9][0-9.\-/ ]{2,28}[0-9]")
#: CD-14 (obra 0811): o valor que o Editar passa ao validador do site no lugar da UC (que ele não
#: lê: a troca de UC tem a regra própria, `_gz_ler_uc`)
UC_FORA_DA_VALIDACAO = "000"
#: por que o dependente sai (POP-07; falecimento e o adulto que sai sem o titular: com o gestor)
MOTIVOS_SAIDA = (("pedido_titular", "Pedido do titular"),
                 ("mudou", "Mudou de casa ou de cidade"),
                 ("outro", "Outro motivo"))
#: R4b (regra do dono: SÓ UM TITULAR POR UC, em qualquer convênio e unidade): a mesma resposta para
#: outra família do convênio, de outro convênio, de outra unidade ou de outro pedido — sem revelar de
#: quem é nem de onde
TEXTO_UC_OUTRA_FAMILIA = ("Esta UC já tem um titular ativo. Se a pessoa anterior se mudou (casa "
                          "alugada, por exemplo), ela precisa cancelar o contrato dela para liberar a "
                          "UC para um novo titular. Fale com o gestor.")
#: R4f (R4e-I1): a conferência da UC nas prévias conta no teto do Contrato de Dependentes
TEXTO_TETO_UC = ("Muitas tentativas nesta hora. Espere um pouco ou fale com o gestor.")
ROTULO_UC = "UC (conta de luz)"
ROTULO_SAI = "Tirar dependente"
#: FR15: o envio com exclusão e a assinatura eletrônica desses termos desligada
TEXTO_PAPEL_OBRIGATORIO = ("Este envio tem exclusão de dependente: com a assinatura eletrônica "
                           "desses termos desligada, ele é assinado em papel, aqui na unidade.")
#: FR14: a assinatura eletrônica dos termos de exclusão e cancelamento desligada (o padrão)
TEXTO_EXCLUSAO_SO_PAPEL = ("Para tirar um dependente do contrato, use \"Exclusão ou "
                           "cancelamento\" na lista: o termo é impresso e assinado na unidade.")

ORIGEM_EDITAR = "Gestão de Contratos (Editar contrato)"
#: O3T3A (D2): o detalhe do registro de acessos quando o Editar gravou dado sem termo
CAMPO_DADO_LIVRE = "dado livre"
EDITAR_POR_HORA = 30
#: o formulário → o cadastro do titular
CAMPOS_TITULAR_FORM = ("nome", "nascimento", "sexo", "email", "cep", "endereco", "numero",
                       "complemento", "bairro", "cidade", "uf")
ROTULOS_PARCEIRO = {"name": "Nome", "data_nascimento": "Nascimento", "sexo": "Sexo",
                    "email": "E-mail", "zip": "CEP", "street": "Endereço",
                    "street2": "Complemento e bairro", "city": "Cidade", "state_id": "UF",
                    "vat": "CPF", "gz_nome_mae": "Nome da mãe", "gz_nome_pai": "Nome do pai"}
CAMPOS_DEPENDENTE_FORM = {"nome": "name", "data_nascimento": "data_nascimento", "cpf": "vat",
                          "nome_mae": "gz_nome_mae", "nome_pai": "gz_nome_pai"}


def _moeda_br(valor):
    texto = "{:,.2f}".format(valor or 0.0)
    return "R$ " + texto.replace(",", "X").replace(".", ",").replace("X", ".")


def _celular_formatado(numero):
    from .consultas import celular_formatado
    return celular_formatado(numero)


def _cpf_formatado(digitos):
    return "%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9], digitos[9:]) \
        if len(digitos) == 11 else False


def rotulos_do_resumo(resumo):
    """Os rótulos do aditivo ("nome", "Lia: nascimento", "UC (conta de luz)") das linhas do
    "antes → depois" do balcão, sem repetir."""
    return list(dict.fromkeys(
        "%s: %s" % (m["quem"].replace("Dependente ", ""), m["rotulo"].lower())
        if m["quem"] != "Titular" else (
            m["rotulo"] if m["rotulo"] == ROTULO_UC else m["rotulo"].lower()) for m in resumo))


def resumo_sem_email(resumo):
    """O "antes → depois" sem a linha do e-mail do titular (item 8, obra 0811)."""
    return [item for item in (resumo if isinstance(resumo, list) else [])
            if not (isinstance(item, dict) and item.get("quem") == "Titular"
                    and item.get("rotulo") == ROTULOS_PARCEIRO["email"])]


def dados_sem_email(dados):
    """Os dados do aditivo sem o e-mail do titular e sem o rótulo "e-mail" (item 8, obra 0811)."""
    dados = dict(dados) if isinstance(dados, dict) else {}
    rotulo = ROTULOS_PARCEIRO["email"].lower()
    dados["titular"] = {campo: valor for campo, valor in (dados.get("titular") or {}).items()
                        if campo != "email"}
    dados["rotulos"] = [r for r in (dados.get("rotulos") or []) if str(r).lower() != rotulo]
    return dados


def aditivo_sem_email(dados, resumo):
    """item 8 (obra 0811, Q6): (dados, resumo) do aditivo SEM o e-mail do titular — o e-mail não
    muda mais por aditivo (só pelo "Atualizar contato"). `dados` vazio ({}) = não sobrou nada a
    aplicar (o aditivo só trocava o e-mail)."""
    limpo = dados_sem_email(dados)
    if not limpo["titular"] and not limpo.get("dependentes") and not limpo.get("uc"):
        return {}, resumo_sem_email(resumo)
    return limpo, resumo_sem_email(resumo)


class GzRecepcaoEditar(models.AbstractModel):
    _name = "gz.recepcao.editar"
    _description = "Gestão de Contratos: Editar contrato (aditivo ou inclusão; só pelo servidor)"

    # ── o contrato que se edita ─────────────────────────────────────────
    @api.model
    def _gz_contrato_assinado(self, vinculo):
        """O contrato de ADESÃO assinado no sistema novo deste titular (o que o aditivo retifica),
        o mais novo que vale — ou vazio."""
        tipo = self.env.ref("gz_contratos_clinica.tipo_termo_adesao", raise_if_not_found=False)
        if not vinculo or not tipo:
            return self.env["gz.contrato"]
        # 2611a (OD-05): a adesão assinada EM PAPEL (FR9: o idoso sem celular) também vale — o
        # papel anexado é a prova, como o lacre da assinatura eletrônica. Antes, só o hash do
        # gz_sign contava e o "Editar contrato" sumia para quem assinou no balcão.
        candidatos = self.env["gz.contrato"].sudo().with_context(bin_size=True).search([
            ("vinculo_id", "=", vinculo.id), ("tipo_id", "=", tipo.id),
            ("estado", "=", "assinado"), ("gz_rc_vigencia", "!=", "substituido"),
            "|", ("request_id.documento_assinado_hash", "!=", False),
            ("assinatura_meio", "=", "papel")], order="id desc")
        return candidatos.filtered(
            lambda c: c.request_id.documento_assinado_hash
            or (c.assinatura_meio == "papel" and c.papel_documento))[:1].with_context(
                bin_size=False)

    @api.model
    def _gz_vinculo(self, ator, vinculo_id):
        """O vínculo de TITULAR ativo, de um convênio DESTA unidade com o autoatendimento, com
        contrato assinado no sistema novo — ou vazio (a porta responde o 404 neutro)."""
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        if not ator.unidade or not isinstance(vinculo_id, int):
            return Vinculo.browse()
        convenios = self.env["gz.recepcao.contrato"]._gz_convenios(ator.unidade)
        vinculo = Vinculo.search([("id", "=", vinculo_id), ("tipo_titularidade", "=", "titular"),
                                  ("ativo", "=", True), ("convenio_id", "in", convenios.ids)],
                                 limit=1)
        return vinculo if vinculo and self._gz_contrato_assinado(vinculo) else Vinculo.browse()

    @api.model
    def _gz_url(self, vinculo, unidade):
        """O endereço do "Editar contrato" deste vínculo, quando ele vale aqui (ou "")."""
        if not vinculo or vinculo.tipo_titularidade != "titular" or not vinculo.ativo:
            return ""
        convenios = self.env["gz.recepcao.contrato"]._gz_convenios(unidade)
        if vinculo.convenio_id not in convenios or not self._gz_contrato_assinado(vinculo):
            return ""
        return "/recepcao/contratos/editar/%d" % vinculo.id

    @api.model
    def _gz_url_porta(self, vinculo, unidade):
        """OP (dono, 25/11): o destino ÚNICO de todo botão "Editar contrato" do balcão — a busca do
        topo, as filas (Concluídos, Ligar), o "Contrato de dependentes" e o "Alterar dependentes ou
        editar contrato": a ficha da família, com o "O que a pessoa quer fazer?" (a porta única da
        O4A). Do dependente, a família do titular dele (com a linha dele em destaque); do titular
        cancelado, a ficha também (lá só aparece "Voltar a ser associado"). O convênio tem de ser
        desta unidade (ou o sem unidade, que vale em todas: o domínio da porta `_gz_familia`) —
        senão "". O formulário `/editar/<id>` (`_gz_url`) fica só como destino dos cartões."""
        vinculo = vinculo.sudo() if vinculo else vinculo
        if not vinculo or not unidade \
                or vinculo.convenio_id.convenio_company_id.id not in (unidade.id, False):
            return ""
        return self.env["gz.recepcao.familia"]._gz_url(vinculo)

    @api.model
    def _gz_familia(self, vinculo):
        return self.env["gz.clinica.paciente.convenio"]._gz_vinculos_familia(
            vinculo.paciente_id, vinculo.convenio_id).sudo().sorted("id")

    # ── o formulário ────────────────────────────────────────────────────
    @api.model
    def _gz_endereco_partes(self, parceiro):
        rua, numero = (parceiro.street or ""), ""
        if ", " in rua:
            rua, numero = rua.rsplit(", ", 1)
        resto = [p.strip() for p in (parceiro.street2 or "").split(" · ") if p.strip()]
        complemento, bairro = ("", resto[0]) if len(resto) == 1 else (
            (resto[0], " · ".join(resto[1:])) if resto else ("", ""))
        return {"endereco": rua.strip(), "numero": numero.strip(), "complemento": complemento,
                "bairro": bairro}

    @api.model
    def _gz_motivo_email_registrado(self, titular):
        """O último "Não tem e-mail" registrado para este titular (no pedido de adesão, no
        Corrigir ou num Editar anterior), ou vazio."""
        cpf = so_digitos(titular.vat)
        dominio = [("t_sem_email_motivo", "!=", False)] + (
            ["|", ("titular_id", "=", titular.id), ("cpf", "=", cpf)] if cpf
            else [("titular_id", "=", titular.id)])
        ultimo = self.env["gz.clinica.adesao"].sudo().with_context(active_test=False).search(
            dominio, order="id desc", limit=1)
        return ultimo.t_sem_email_motivo or ""

    @api.model
    def _gz_form(self, vinculo):
        titular = vinculo.paciente_id.sudo()
        dados = {"nome": titular.name or "",
                 "nascimento": str(titular.data_nascimento or ""), "sexo": titular.sexo or "",
                 "email": titular.email or "", "sem_email": not titular.email,
                 # R4e: o titular sem e-mail traz o ÚLTIMO motivo registrado (editável)
                 "motivo_email": "" if titular.email else self._gz_motivo_email_registrado(
                     titular),
                 "cep": so_digitos(titular.zip or ""),
                 "cidade": titular.city or "", "uf": titular.state_id.code or "",
                 "uc": self._gz_uc_atual(vinculo)}
        dados.update(self._gz_endereco_partes(titular))
        dependentes = []
        for dep in self._gz_familia(vinculo):
            pessoa = dep.paciente_id
            digitos = so_digitos(pessoa.vat)
            dependentes.append({"vid": dep.id, "nome": pessoa.name or "",
                                "data_nascimento": str(pessoa.data_nascimento or ""),
                                "cpf": _cpf_formatado(digitos) or "",
                                "nome_mae": pessoa.gz_nome_mae or "",
                                "nome_pai": pessoa.gz_nome_pai or "",
                                # RA-1 (Q60): a recusa PRONTA do núcleo (`_gz_recusa_saida`), a
                                # mesma frase de todo canal; a tela a mostra sem moldura
                                "sai": "", "bloqueio": dep.sudo()._gz_recusa_saida()})
        plano = vinculo.plano_id.sudo()
        return {"titular": dados, "dependentes": dependentes,
                "uc": self._gz_uc_atual(vinculo),
                "convenio": vinculo.convenio_id._gz_adesao_nome_publico(),
                "celular_final": so_digitos(titular.phone)[-4:],
                # FR6: o celular inteiro na tela (a área nunca mascara CPF e celular)
                "celular": _celular_formatado(titular.phone),
                "original": self._gz_contrato_assinado(vinculo).name or "",
                "quarentena": plano.quarentena_reinclusao_dias or 0,
                "motivos_saida": MOTIVOS_SAIDA,
                # FR15: a exclusão volta ao Editar (botão por dependente); com a assinatura
                # eletrônica desses termos desligada, o envio com exclusão vai para o papel
                "exclusao_aqui": True,
                "exclusao_em_papel": not self.env["gz.recepcao.saida"]._gz_eletronica()}

    @api.model
    def _gz_uc_atual(self, vinculo):
        return vinculo.sudo().uc_id.numero or vinculo.sudo().numero_identificacao or ""

    @api.model
    def _gz_versao(self, vinculo):
        bruto = json.dumps([vinculo.id, self._gz_form(vinculo)], sort_keys=True, default=str)
        return hashlib.sha256(bruto.encode()).hexdigest()[:40]

    # ── o que mudou (sem gravar) ────────────────────────────────────────
    @api.model
    def _gz_ler_form(self, vinculo, unidade, titular_form, dependentes_form, sem_email_motivo,
                     conferir, previa=False):
        """{"dados", "resumo", "rotulos", "uc", "excluir", "resumo_aditivo"}: o formulário LIDO e
        validado pelo balcão, na ordem de hoje — o titular pela regra do autoatendimento, a UC (com
        o teto e o registro na prévia), e por dependente o motivo e o bloqueio da exclusão, a regra
        da linha e `conferir(dep, mudancas, valida)` (as conferências do NÚCLEO: troca × correção e
        o CPF novo). Os textos do "antes → depois" são do balcão; a regra é do `gz_clinica`.
        Onda 3, T2: só `_gz_mudancas_do_form` chama."""
        titular = vinculo.paciente_id.sudo()
        atual = self._gz_form(vinculo)["titular"]
        entrada = {campo: (titular_form or {}).get(campo, atual.get(campo)) for campo in
                   CAMPOS_TITULAR_FORM}
        # item 8 (obra 0811, Q6): o e-mail do Editar é SEMPRE o do cadastro. Trocar o e-mail é o
        # "Atualizar contato" (código no e-mail novo); o que vier no formulário não é lido — senão
        # o termo, a cópia assinada e, na assinatura, o cadastro iriam para um e-mail não provado.
        entrada["email"] = atual["email"]
        motivo = sem_email_motivo.strip() if isinstance(sem_email_motivo, str) else ""
        if not entrada["email"] and not motivo:
            raise UserError(_("O titular está sem e-mail no cadastro: escreva por que (o e-mail "
                              "novo entra pelo \"Atualizar contato\")."))
        # CD-14 (obra 0811): a UC não se lê por aqui (a troca de UC é `_gz_ler_uc`, abaixo). O
        # validador do site exige uma UC de 3 a 20 números, e a do vínculo pode não ter (cadastro
        # antigo, "UC-…"): o Editar recusava "Informe o número da UC" ao mudar o número da casa.
        entrada.update(uc=UC_FORA_DA_VALIDACAO, tipo_documento="")
        Adesao = self.env["gz.clinica.adesao"]
        modelo = Adesao.new({"company_id": unidade.id, "tipo": "cadastro",
                             "convenio_id": vinculo.convenio_id.id})
        # obra 0811 (N2b): o e-mail confere contra o TITULAR (`pessoa`; o `modelo` em memória não
        # tem contra quem) e quem digitou é a equipe (a recusa diz o motivo)
        vals = modelo._gz_validar_titular(entrada, documentos_depois=True,
                                          sem_email_motivo=sem_email_motivo,
                                          pessoa=vinculo.paciente_id, canal=CANAL_EQUIPE)
        pais = self.env.ref("base.br", raise_if_not_found=False)
        estado = self.env["res.country.state"].sudo().search(
            [("code", "=", vals["t_uf"]), ("country_id", "=", pais.id if pais else False)], limit=1)
        novos = {
            "name": vals["t_nome"], "data_nascimento": vals["t_nascimento"],
            "sexo": vals["t_sexo"],
            "zip": "%s-%s" % (vals["t_cep"][:5], vals["t_cep"][5:]),
            "street": "%s, %s" % (vals["t_endereco"], vals["t_numero"]),
            "street2": " · ".join(x for x in (vals["t_complemento"], vals["t_bairro"]) if x) or False,
            "city": vals["t_cidade"], "state_id": estado.id or False,
        }
        dados, resumo = {"titular": {}, "dependentes": {}}, []
        # O3T3A (D2): (quem, campo) de cada linha do `resumo`, na mesma ordem — para separar o que
        # o núcleo diz que muda SEM termo (`sem_termo`) do que vai ao aditivo
        chaves = []
        for campo, valor in novos.items():
            antes = titular[campo].id if campo == "state_id" else titular[campo]
            if campo == "zip":
                igual = so_digitos(antes or "") == so_digitos(valor or "")
            elif isinstance(antes, str) or isinstance(valor, str):
                igual = " ".join(str(antes or "").split()) == " ".join(str(valor or "").split())
            else:
                igual = (antes or False) == (valor or False)
            if igual:
                continue
            dados["titular"][campo] = valor.isoformat() if hasattr(valor, "isoformat") else valor
            mostrar = (lambda v: self.env["res.country.state"].browse(v).code if v else "") \
                if campo == "state_id" else (lambda v, c=campo: formatar(c, v, True))
            resumo.append({"quem": "Titular", "rotulo": ROTULOS_PARCEIRO[campo],
                           "antes": mostrar(antes), "depois": mostrar(valor)})
            chaves.append(("titular", campo))
        # FR4: a troca de UC (o bloco `uc` do aditivo; o efeito é do `gz_clinica`)
        uc = self._gz_ler_uc(vinculo, (titular_form or {}).get("uc"),
                             unidade=unidade if previa else None)
        if uc:
            dados["uc"] = uc
            resumo.append({"quem": "Titular", "rotulo": ROTULO_UC, "antes": uc["de"],
                           "depois": uc["para"]})
            chaves.append(("titular", "uc"))
        familia = self._gz_familia(vinculo)
        Linha = self.env["gz.clinica.adesao.dependente"]
        hoje = unidade._gz_hoje()
        filiacao = bool(unidade.sudo().gz_filiacao_obrigatoria)
        excluir, resumo_saida = {}, []
        for item in dependentes_form or []:
            try:
                dep = familia.filtered(lambda v, i=int(item.get("vid")): v.id == i)
            except (TypeError, ValueError, AttributeError):
                dep = familia.browse()
            if not dep:
                raise UserError(_("O contrato mudou nesta página (um dependente saiu ou não é desta "
                                  "família). Recarregue e tente de novo."))
            pessoa = dep.paciente_id
            quem = "Dependente %s" % (primeiro_nome_seguro(pessoa.name) or "")
            sai = item.get("sai") if isinstance(item.get("sai"), str) else ""
            if sai:
                # FR4: a exclusão (o termo de exclusão que já existe; a saída na assinatura).
                # FR15: com a assinatura eletrônica destes termos desligada, o envio vai para o
                # PAPEL (`_gz_previa`/`_gz_montar`), em vez de recusar.
                if sai not in dict(MOTIVOS_SAIDA):
                    raise UserError(_("Escolha por que %s sai do contrato.")
                                    % (primeiro_nome_seguro(pessoa.name) or _("o dependente")))
                # Q60: a recusa única do núcleo (o mesmo texto em todo canal)
                dep.sudo()._gz_exigir_saida_livre()
                excluir[dep.id] = sai
                resumo_saida.append({"quem": quem, "rotulo": ROTULO_SAI, "antes": "No contrato",
                                     "depois": "Sai (%s)" % dict(MOTIVOS_SAIDA)[sai].lower()})
                continue
            atual_dep = {"nome": pessoa.name or "", "data_nascimento": pessoa.data_nascimento,
                         "cpf": so_digitos(pessoa.vat), "nome_mae": pessoa.gz_nome_mae or "",
                         "nome_pai": pessoa.gz_nome_pai or ""}
            entrada_dep = {campo: item.get(campo) if isinstance(item.get(campo), str)
                           else (atual_dep[campo] or "") for campo in CAMPOS_DEPENDENTE_FORM}
            mudou = any(normal(c, entrada_dep[c]) != normal(c, atual_dep[c])
                        for c in CAMPOS_DEPENDENTE_FORM)
            if not mudou:
                continue
            valida, erro = Linha._gz_validar(dict(entrada_dep, parentesco="outro"),
                                             filiacao_obrigatoria=filiacao,
                                             exigir_cpf="por_idade", hoje=hoje)
            if erro:
                raise UserError(erro)
            mudancas = self._gz_mudancas_do_dependente(valida, atual_dep)
            conferir(dep, mudancas, valida)
            self._gz_resumo_do_dependente(resumo, quem, valida, atual_dep, chaves=chaves,
                                          vid=dep.id)
            if mudancas:
                dados["dependentes"][str(dep.id)] = mudancas
        rotulos = rotulos_do_resumo(resumo)
        dados["rotulos"] = [r if r != ROTULO_UC else "UC" for r in rotulos]
        rotulos_saida = ["%s: sai do contrato" % m["quem"].replace("Dependente ", "")
                         for m in resumo_saida]
        return {"dados": dados if resumo else {}, "resumo": resumo + resumo_saida,
                "resumo_aditivo": resumo, "rotulos": rotulos + rotulos_saida, "uc": uc,
                "excluir": excluir, "chaves": chaves, "rotulos_saida": rotulos_saida,
                "resumo_saida": resumo_saida}

    @api.model
    def _gz_mudancas_do_dependente(self, valida, atual_dep):
        """{campo do cadastro: valor novo} do dependente — o mesmo bloco do aditivo que o laço de
        `_gz_ler` monta (CPF formatado, data ISO, vazio = False)."""
        mudancas = {}
        for campo, destino in CAMPOS_DEPENDENTE_FORM.items():
            novo = valida[campo]
            if normal(campo, novo) == normal(campo, atual_dep[campo]):
                continue
            if campo == "cpf":
                novo = _cpf_formatado(novo) if novo else False
            mudancas[destino] = novo.isoformat() if hasattr(novo, "isoformat") else (novo or False)
        return mudancas

    @api.model
    def _gz_resumo_do_dependente(self, resumo, quem, valida, atual_dep, chaves=None, vid=None):
        """Acrescenta a `resumo` o antes → depois do dependente (o mesmo texto de `_gz_ler`) e, a
        `chaves`, o (vínculo, campo do cadastro) de cada linha."""
        for campo, destino in CAMPOS_DEPENDENTE_FORM.items():
            novo, velho = valida[campo], atual_dep[campo]
            if normal(campo, novo) == normal(campo, velho):
                continue
            if campo == "cpf":
                novo = _cpf_formatado(novo) if novo else False
            resumo.append({"quem": quem, "rotulo": ROTULOS_PARCEIRO[destino],
                           "antes": formatar(campo, velho, True),
                           "depois": formatar(campo, novo, True)})
            if chaves is not None:
                chaves.append((vid, destino))

    @api.model
    def _gz_ler_uc(self, vinculo, texto, unidade=None):
        """{"de", "para"} da troca de UC, ou {} (a UC não mudou). A UC nova: de 4 a 20 números, de
        nenhuma outra família do convênio (a regra do `gz_clinica`) nem de outro pedido aberto da
        cooperativa."""
        if not isinstance(texto, str):
            return {}
        para = " ".join(texto.split())
        de = self._gz_uc_atual(vinculo)
        if so_digitos(para) == so_digitos(de):
            return {}
        digitos = so_digitos(para)
        if not UC_FORMATO.fullmatch(para) or not \
                UC_DIGITOS_MINIMO <= len(digitos) <= UC_DIGITOS_MAXIMO:
            raise UserError(_("Digite a UC nova como está na conta de luz (de %(a)s a %(b)s "
                              "números).") % {"a": UC_DIGITOS_MINIMO, "b": UC_DIGITOS_MAXIMO})
        cpf = so_digitos(vinculo.paciente_id.vat)

        def ocupada():
            return vinculo.sudo().gz_uc_em_outra_familia(para) \
                or self._gz_uc_ocupada(digitos, cpf, convenio=vinculo.sudo().convenio_id)

        if unidade is not None:
            # a PRÉVIA (R4f, R4e-I1): no teto e no registro, como o Contrato de Dependentes
            self._gz_uc_conferir_na_previa(unidade, ocupada)
        elif ocupada():
            raise UserError(TEXTO_UC_OUTRA_FAMILIA)
        return {"de": de, "para": para}

    @api.model
    def _gz_uc_conferir_na_previa(self, unidade, ocupada):
        """R4f (R4e-I1): a resposta "esta UC já tem titular" diz só existe/não existe, mas nas
        prévias (Editar, "revisar" do Corrigir) ela não contava em teto nenhum. Agora conta no MESMO
        teto do Contrato de Dependentes (`contrato_novo` + `contrato_negado`, 30 por hora) e a recusa
        é registrada como lá (`contrato_negado`, campo "uc"). `ocupada`: a checagem (função)."""
        Log = self.env["gz.recepcao.log"]
        if Log._gz_contar("contrato_novo") + Log._gz_contar("contrato_negado") \
                >= CONTRATOS_POR_HORA:
            raise UserError(TEXTO_TETO_UC)
        if ocupada():
            Log._gz_registrar("contrato_negado", empresa=unidade, campo="uc")
            raise UserError(TEXTO_UC_OUTRA_FAMILIA)

    @api.model
    def _gz_uc_ocupada(self, digitos, cpf_dono="", so_titular=False, convenio=None):
        """A regra do dono "**só um titular por UC**" na área. True quando a UC (pela chave do
        núcleo: os dígitos sem os zeros à esquerda) já tem um TITULAR ATIVO de outra pessoa (não a
        do `cpf_dono`) no convênio `convenio`, ou um pedido em andamento de outra pessoa no MESMO
        convênio.

        Onda 1 (P1, D11 do dono, 24/11/2026): o titular ativo vem do NÚCLEO
        (`gz.clinica.paciente.convenio._gz_uc_ocupada`, a mesma leitura do índice "um titular por
        UC" e do aditivo); em OUTRO convênio a UC não é recusada (só o alerta do núcleo). Antes
        (R4b) a área recusava em qualquer convênio e unidade. Sem `convenio` (quem ainda não passa),
        confere em TODOS os convênios — o lado seguro. SQL que só conta (nenhum dado sai daqui)."""
        if not digitos:
            return False
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        convenios = convenio if convenio else self.env["res.partner"].sudo().search(
            [("is_convenio", "=", True), ("is_cooperativa", "=", True)])
        for um in convenios:
            if Vinculo._gz_uc_ocupada(um, digitos, cpf_dono=cpf_dono):
                return True
        if so_titular:
            # R4f (aprovar): só o titular ATIVO; dois pedidos abertos da mesma UC não se travam
            return False
        chaves = {um.id: Vinculo._gz_chave_de(um, self.env["gz.clinica.uc"], digitos)
                  for um in convenios}
        chaves = {cid: chave for cid, chave in chaves.items() if chave}
        if not chaves:
            return False
        cr = self.env.cr
        cr.execute("""
            SELECT 1 FROM gz_clinica_adesao
             WHERE estado IN %s AND t_uc IS NOT NULL AND convenio_id IN %s
               AND NULLIF(ltrim(regexp_replace(t_uc, '[^0-9]', '', 'g'), '0'), '') IN %s
               AND COALESCE(cpf, '') != %s LIMIT 1""",
            (tuple(ESTADOS_ABERTOS), tuple(chaves), tuple(set(chaves.values())),
             so_digitos(cpf_dono or "")))
        return bool(cr.fetchone())

    @api.model
    def _gz_recusar_inclusao_titular_falecido(self, vinculo, novos):
        """BUG-06/C12: o "Editar contrato" recusa a INCLUSÃO (e a troca: sai um, entra outro) de
        dependente quando o TITULAR tem falecimento informado ou confirmado, com a frase que aponta
        "Transferir titularidade" (o gestor). A regra mora no vínculo (`gz_clinica`); exclusão,
        cancelamento e a correção de dados continuam livres."""
        if novos and isinstance(novos, list):
            self.env["gz.clinica.paciente.convenio"]._gz_recusar_inclusao_se_titular_falecido(
                vinculo.sudo().paciente_id)

    @api.model
    def _gz_previa(self, vinculo, unidade, titular_form, dependentes_form, novos,
                   sem_email_motivo):
        """{"resumo", "resumo_aditivo", "novos" (nomes), "uc", "saem" (nomes), "quarentena",
        "erro", "termos", "trocas", "mensalidade_*", "papel_obrigatorio", "sem_celular",
        "versao_familia"} — o "O que muda" da revisão. Onda 3, T2: pelo núcleo
        (`_gz_previa_via_nucleo`); a fotografia (`test_o3_fotografia`) garante o mesmo de antes."""
        return self._gz_previa_via_nucleo(vinculo, unidade, titular_form, dependentes_form, novos,
                                          sem_email_motivo)

    @api.model
    def _gz_novos_com_cadastro(self, novos):
        """C13 (onda 2, O2D): quem dos dependentes NOVOS já tem cadastro (pelo CPF; o ARQUIVADO
        também conta) — a quarentena deles é conferida na prévia. Onda 3, T2: a busca é a do
        núcleo (`_gz_pessoas_com_cadastro`), a mesma que a prévia do núcleo usa."""
        return self.env["gz.clinica.paciente.convenio"].sudo()._gz_pessoas_com_cadastro(
            novos if isinstance(novos, list) else [])

    # ── onda 3: o adaptador do núcleo (a prévia e a gravação do Editar passam por aqui) ──
    @api.model
    def _gz_mudancas_do_form(self, vinculo, unidade, titular_form, dependentes_form, novos,
                             sem_email_motivo, previa=True):
        """O formulário do "Editar contrato" no dicionário `mudancas` do núcleo
        (`gz.clinica.paciente.convenio._gz_previa_alteracao`, PLANO_O3 §2), sem gravar nada.

        Valida como hoje e NA MESMA ORDEM (a primeira recusa sobe como `UserError`): o titular pela
        regra do autoatendimento, o e-mail sempre o do cadastro e o motivo de sem e-mail; a UC com
        o teto e o registro da prévia e o pedido aberto (o que só o balcão tem); por dependente, na
        ordem do formulário, o motivo e o bloqueio da exclusão, a regra da linha
        (`Linha._gz_validar`) e, do NÚCLEO, a troca × correção (`_gz_conferir_correcao_dependente`)
        e o CPF novo (`_gz_conferir_cpf_novo`); por fim os dependentes novos pela regra do site.

        Devolve {"mudancas", "lido", "nomes"}: `mudancas` no formato do 20 sem `trocar` nem
        `data_saida` (`titular`, `uc`, `dependentes`, `excluir`, `incluir` — as pessoas já
        validadas, com `paciente_existente_id` quando o CPF já tem cadastro, para a quarentena);
        `lido` o de `_gz_ler_form`; `nomes` os nomes dos dependentes novos. `excluir` leva a
        CHAVE do motivo (`MOTIVOS_SAIDA`): o termo de exclusão escreve o rótulo. `previa=False` (a
        gravação): a UC ocupada recusa sem o teto e o registro da prévia, como antes."""
        titular_vinculo = vinculo.sudo()

        def conferir(dep, mudancas_dep, valida):
            # `mudou` no formato do aditivo ({campo do cadastro: valor novo}); sem histórico no T1.
            # Os nomes das frases são os de hoje: o primeiro nome do CADASTRO na troca × correção
            # e o nome NOVO validado no CPF (`editar.py`, FR15)
            pessoa = dep.paciente_id.sudo()
            titular_vinculo._gz_conferir_correcao_dependente(
                dep, dict(mudancas_dep), None, nome=primeiro_nome_seguro(pessoa.name) or None)
            if valida["cpf"]:
                titular_vinculo._gz_conferir_cpf_novo(valida["cpf"], pessoa, nome=valida["nome"])

        lido = self._gz_ler_form(vinculo, unidade, titular_form, dependentes_form,
                                 sem_email_motivo, conferir, previa=previa)
        incluir = self._gz_novos_validados(vinculo, unidade, novos)
        mudancas = {}
        if lido["dados"].get("titular"):
            mudancas["titular"] = dict(lido["dados"]["titular"])
        if lido["uc"]:
            mudancas["uc"] = lido["uc"]["para"]
        if lido["dados"].get("dependentes"):
            mudancas["dependentes"] = {vid: dict(valores) for vid, valores in
                                       lido["dados"]["dependentes"].items()}
        if lido["excluir"]:
            mudancas["excluir"] = {str(vid): motivo for vid, motivo in lido["excluir"].items()}
        if incluir:
            mudancas["incluir"] = incluir
        return {"mudancas": mudancas, "lido": lido, "nomes": [p["nome"] for p in incluir]}

    @api.model
    def _gz_novos_validados(self, vinculo, unidade, novos):
        """As pessoas NOVAS validadas pela regra do site (os `vals` de
        `_gz_validar_dependentes_do_site`), cada uma com
        `paciente_existente_id` (o cadastro do CPF, também o arquivado — `_gz_novos_com_cadastro`)
        ou False."""
        if not novos:
            return []
        modelo = self.env["gz.clinica.adesao"].new({
            "company_id": unidade.id, "tipo": "inclusao", "convenio_id": vinculo.convenio_id.id,
            "cpf": so_digitos(vinculo.paciente_id.vat)})
        pessoas = [dict(vals) for _d, vals in modelo._gz_validar_dependentes_do_site(novos)]
        cadastros = self._gz_novos_com_cadastro(novos)
        por_cpf = {so_digitos(p.vat): p.id for p in cadastros}
        for pessoa in pessoas:
            pessoa["paciente_existente_id"] = por_cpf.get(pessoa.get("cpf") or "", False)
        return pessoas

    @api.model
    def _gz_separar_livres(self, lido, sem_termo):
        """O3T3A (D2): o "antes → depois" do balcão separado pelo que o NÚCLEO diz que muda sem
        termo (`sem_termo` da prévia: linhas {"quem": "titular" | vid, "campo"}). Devolve
        {"resumo_aditivo", "livres", "rotulos_aditivo", "rotulos_livres", "resumo_termos"}: o que
        vai ao aditivo (linhas e rótulos), o que muda na hora e o resumo dos termos (aditivo + quem
        sai), na ordem do formulário."""
        livres_chaves = {(str(linha.get("quem")), linha.get("campo"))
                         for linha in sem_termo or [] if isinstance(linha, dict)}
        aditivo, livres = [], []
        for linha, (quem, campo) in zip(lido["resumo_aditivo"], lido["chaves"]):
            (livres if (str(quem), campo) in livres_chaves else aditivo).append(linha)
        return {"resumo_aditivo": aditivo, "livres": livres,
                "rotulos_aditivo": rotulos_do_resumo(aditivo),
                "rotulos_livres": rotulos_do_resumo(livres),
                "resumo_termos": aditivo + lido["resumo_saida"]}

    @api.model
    def _gz_previa_via_nucleo(self, vinculo, unidade, titular_form, dependentes_form, novos,
                              sem_email_motivo):
        """O MESMO dicionário de `_gz_previa`, pelo núcleo: o formulário vira `mudancas`
        (`_gz_mudancas_do_form`) e o `gz_clinica` responde (`_gz_previa_alteracao`): a recusa, o
        limite e as trocas, o plano (aditivo, UC, quem sai, quem entra) e a mensalidade. O balcão
        só FORMATA (primeiro nome, termos, papel, sem celular). `versao_familia`: a versão da
        família que a prévia viu (`_gz_alteracao_versao`); a confirmação a devolve e a gravação
        recusa se ela mudou (T2)."""
        from .acoes import texto_do_erro
        vazio = {"resumo": [], "resumo_aditivo": [], "novos": [], "uc": {}, "saem": [],
                 "quarentena": 0}
        try:
            # BUG-06/C12: primeiro, como hoje (o núcleo confere de novo)
            self._gz_recusar_inclusao_titular_falecido(vinculo, novos)
            lido_form = self._gz_mudancas_do_form(vinculo, unidade, titular_form,
                                                  dependentes_form, novos, sem_email_motivo)
        except (UserError, ValidationError) as erro:
            return dict(vazio, erro=texto_do_erro(erro))
        lido = lido_form["lido"]
        if not lido["resumo"] and not lido_form["nomes"]:
            return dict(vazio, erro=_(
                "Nada mudou: inclua um dependente ou corrija um dado para continuar."))
        previa = vinculo.sudo()._gz_previa_alteracao(lido_form["mudancas"])
        if previa.get("erro"):
            return dict(vazio, erro=texto_do_erro(UserError(previa["erro"])))
        plano = previa.get("plano") or {}
        aditivo = plano.get("aditivo") or {}
        uc = aditivo.get("uc") or {}
        uc = {"de": uc.get("de"), "para": uc.get("para")} if uc else {}
        familia = self._gz_familia(vinculo)
        excluir = [int(vid) for vid in (plano.get("excluir") or {})]
        saem = [primeiro_nome_seguro(familia.filtered(lambda v, i=vid: v.id == i).paciente_id.name)
                for vid in excluir]
        nomes = [pessoa.get("nome") for pessoa in (plano.get("incluir") or [])]
        limite = previa.get("limite") or {}
        custo = previa.get("custo") or {}
        # O3T3A (D2): o que muda na hora, sem termo (endereço, sexo, grafia do nome) sai do
        # "O que muda (aditivo)" e vai para `sem_termo` (a chave só aparece quando há)
        separado = self._gz_separar_livres(lido, previa.get("sem_termo"))
        resposta = dict({"resumo": lido["resumo"], "resumo_aditivo": separado["resumo_aditivo"],
                         "novos": nomes, "uc": uc, "saem": saem,
                         "quarentena": vinculo.plano_id.sudo().quarentena_reinclusao_dias or 0,
                         "versao_familia": previa.get("versao") or "", "erro": ""},
                        **self._gz_o_que_vai_acontecer_do_nucleo(
                            vinculo, bool(aditivo), bool(uc), nomes, excluir,
                            limite.get("trocas") or 0, custo, previa))
        if separado["livres"]:
            resposta["sem_termo"] = separado["livres"]
        # BUG-3 (C2): a multa própria de quem sai (S2), pela regra única do núcleo — a mesma que
        # o efeito cobra (a chave só aparece quando há)
        if previa.get("multa"):
            resposta["multa"] = _moeda_br(previa["multa"])
        # Q50 (correção 1 da obra 0512, REV-2): quem volta e saiu por engano — a frase do NÚCLEO
        # (`_gz_frases_desfazer_saida`, na chave própria `desfazer_saida` da prévia — RA-10: um
        # aviso novo do núcleo não ganha o link "Saída por engano") e o caminho do registro para
        # o gestor com o motivo "Saída por engano" (a chave só aparece quando há)
        if previa.get("desfazer_saida"):
            resposta["desfazer_saida"] = list(previa["desfazer_saida"])
        return resposta

    @api.model
    def _gz_o_que_vai_acontecer_do_nucleo(self, vinculo, tem_aditivo, tem_uc, nomes, excluir,
                                          trocas, custo, previa):
        """FR15: a revisão em palavras, com os dados do núcleo (o plano, o limite e o custo) — os
        termos que vão nascer (aditivo, inclusão, exclusão, nesta ordem), as trocas, a mensalidade
        antes e depois, o papel obrigatório (exclusão com a assinatura eletrônica desligada) e o
        aviso de sem celular."""
        termos = []
        if tem_aditivo:
            termos.append(_("Termo aditivo (correção de dados%s)") % (
                " e troca de UC" if tem_uc else ""))
        if nomes:
            termos.append(_("Termo de inclusão (%s)") % ", ".join(nomes))
        if excluir:
            termos.append(_("Termo de exclusão (%s)") % ", ".join(
                primeiro_nome_seguro(p.name) for p in self._gz_familia(vinculo).filtered(
                    lambda v: v.id in excluir).paciente_id))
        if "mensalidade_antes" in custo and "mensalidade_depois" in custo:
            antes, depois = custo["mensalidade_antes"] or 0.0, custo["mensalidade_depois"] or 0.0
            mensalidade = {"mensalidade_antes": _moeda_br(antes),
                           "mensalidade_depois": _moeda_br(depois),
                           "mensalidade_muda": round(antes, 2) != round(depois, 2)}
        else:
            mensalidade = {"mensalidade_antes": previa.get("mensalidade_antes") or "",
                           "mensalidade_depois": previa.get("mensalidade_depois") or "",
                           "mensalidade_muda": bool(previa.get("mensalidade_muda"))}
        papel_obrigatorio = bool(excluir) and not self.env["gz.recepcao.saida"]._gz_eletronica()
        return dict({"termos": termos, "trocas": trocas,
                     "papel_obrigatorio": papel_obrigatorio,
                     "sem_celular": not celular_do_cadastro(vinculo.paciente_id.sudo().phone)},
                    **mensalidade)

    # ── salvar e enviar ────────────────────────────────────────────────
    @api.model
    def _gz_travar_vinculo(self, vinculo):
        """O vínculo do titular fica com esta transação e é TOCADO: a outra recepcionista que
        chega junto espera e, ao pegar a trava, o PostgreSQL recusa ("could not serialize") — o
        Odoo repete a requisição dela, que então vê o pedido aberto desta."""
        cr = self.env.cr
        cr.execute("SET LOCAL lock_timeout = %s", (ESPERA_TRAVA_PEDIDO,))
        cr.execute("SELECT id FROM gz_clinica_paciente_convenio WHERE id = %s FOR NO KEY UPDATE",
                   (vinculo.id,), log_exceptions=False)
        cr.execute("UPDATE gz_clinica_paciente_convenio SET write_date = write_date WHERE id = %s",
                   (vinculo.id,))
        cr.execute("SET LOCAL lock_timeout = DEFAULT")

    @api.model
    def _gz_salvar(self, ator, vinculo, versao, titular_form, dependentes_form, novos,
                   sem_email_motivo, codigo, foto_conta=b"", conta_no_nome=False, papel=False,
                   versao_familia=None):
        """{"ok", "repetido", "erro", "pedido"} — tudo num savepoint. `foto_conta`: a foto da conta
        de luz NOVA (obrigatória quando a UC muda), com `conta_no_nome` (a recepcionista conferiu
        que a conta nova está no nome do titular, F4). Duas versões (onda 3, T2): `versao`, a do
        FORMULÁRIO (`_gz_versao`), e `versao_familia`, a da família que a prévia do núcleo viu
        (`_gz_alteracao_versao`); qualquer uma diferente → `TEXTO_MUDOU_CONTRATO`."""
        Ato = self.env["gz.recepcao.ato"]
        Log = self.env["gz.recepcao.log"]
        if not Ato._gz_valido(codigo):
            return {"ok": False, "repetido": False, "erro": "Recarregue a página e tente de novo."}
        unidade = ator.unidade
        try:
            with self.env.cr.savepoint():
                if not Ato._gz_marcar(codigo, "editar_contrato"):
                    return {"ok": True, "repetido": True, "erro": "",
                            "pedido": self.env["gz.recepcao.contrato"]._gz_ja_criado(codigo)}
                if Log._gz_contar("editou_contrato") >= EDITAR_POR_HORA:
                    raise UserError(_("Muitos contratos editados nesta hora. Espere um pouco ou "
                                      "fale com o gestor."))
                vinculo.invalidate_recordset()
                if not isinstance(versao, str) or versao != self._gz_versao(vinculo):
                    raise UserError(TEXTO_MUDOU_CONTRATO)
                feito = {}
                pedido = self._gz_alterar_pelo_motor(
                    ator, vinculo, titular_form, dependentes_form, novos, sem_email_motivo,
                    codigo, foto_conta, conta_no_nome, papel,
                    versao_familia if isinstance(versao_familia, str) else None, feito)
                if pedido:
                    self.env.cr.execute("UPDATE gz_recepcao_ato SET pedido_id = %s "
                                        "WHERE usuario_id = %s AND codigo = %s",
                                        (pedido.id, self.env.uid, codigo))
                # O3T3A (D2): só dado livre = nenhum pedido; misto = o rótulo + "dado livre"
                campo = " + ".join(parte for parte in (
                    self._gz_rotulo_do_ato(pedido) if pedido else "",
                    CAMPO_DADO_LIVRE if feito.get("livres") else "") if parte)
                Log._gz_registrar("editou_contrato", empresa=unidade, pedido=pedido or None,
                                  campo=campo)
        except AccessError:
            return {"ok": False, "repetido": False,
                    "erro": "Não deu para salvar este contrato. Volte para a lista."}
        except (UserError, ValidationError) as erro:
            from .acoes import texto_do_erro
            return {"ok": False, "repetido": False, "erro": texto_do_erro(erro)}
        return {"ok": True, "repetido": False, "erro": "", "pedido": pedido,
                "livre": not pedido and bool(feito.get("livres"))}

    @api.model
    def _gz_alterar_pelo_motor(self, ator, vinculo, titular_form, dependentes_form, novos,
                               sem_email_motivo, codigo, foto_conta, conta_no_nome, papel,
                               versao_familia, feito):
        """E5 (obra ARQ F3, etapa 3): o "Editar contrato" PELO MOTOR (`alterar`). O balcão traduz
        o formulário no dicionário da alteração (`_gz_mudancas_do_form`: a coleta e a validação
        dos campos) e o motor faz o resto — a regra da alteração do núcleo, a trava, a versão da
        família que a revisão mostrou e, pelo gancho, o pedido de sempre (`_gz_montar`). A recusa
        do motor sobe com o texto dela. Devolve o pedido (vazio: só dado livre, já gravado)."""
        self._gz_recusar_inclusao_titular_falecido(vinculo, novos)
        mudancas = self._gz_mudancas_do_form(vinculo, ator.unidade, titular_form,
                                             dependentes_form, novos, sem_email_motivo,
                                             previa=False)["mudancas"]
        form = {"unidade_id": ator.unidade.id, "titular_form": titular_form,
                "dependentes_form": dependentes_form, "novos": novos,
                "sem_email_motivo": sem_email_motivo, "foto_conta": foto_conta,
                "conta_no_nome": conta_no_nome, "papel": papel,
                "versao_familia": versao_familia, "feito": feito}
        resultado = self.env["gz.recepcao.porta"]._gz_motor(
            ator, "alterar", vinculo.sudo(), {"mudancas": mudancas, "form": form,
                                              "balcao": {"papel": bool(papel)}},
            versao_familia, codigo)
        if not resultado["ok"]:
            raise UserError(texto_resultado(resultado))
        return self.env["gz.clinica.adesao"].browse(resultado["pedido_id"] or [])

    @api.model
    def _gz_rotulo_do_ato(self, pedido):
        """O detalhe do registro de acessos: o que o Editar gerou (sem dado pessoal)."""
        partes = []
        if pedido.gz_rc_aditivo:
            partes.append("aditivo")
            if pedido._gz_rc_aditivos().filtered(lambda c: (c.gz_aditivo_dados or {}).get("uc")):
                partes.append("troca de UC")
        if pedido.gz_rc_exclusao:
            partes.append("exclusão")
        if pedido.dependente_ids:
            partes.append("inclusão")
        return " + ".join(partes) or "inclusao"

    @api.model
    def _gz_guardar_conta_nova(self, pedido, foto_conta):
        """A foto da conta de luz NOVA (a troca de UC) no pedido do Editar, validada pela regra das
        fotos do autoatendimento (`_gz_valores_arquivo`: tipo e tamanho). O pedido de inclusão não
        passa pela captura do balcão (que é só do cadastro novo): grava o sistema, com a nota."""
        import base64
        from odoo.addons.gz_clinica_adesao.models.captura_balcao import CAPTURA_MAX_BYTES
        registro = pedido.sudo()
        valores = registro._gz_valores_arquivo(
            "foto_conta", base64.b64encode(foto_conta).decode(), _("Conta de luz nova"),
            CAPTURA_MAX_BYTES)
        registro.write(valores)
        registro.message_post(body=_("📷 Conta de luz nova (troca de UC) capturada na Gestão de "
                                     "Contratos por %s; conferido: a conta está no nome do "
                                     "titular.") % self.env.user.name,
                              subtype_xmlid="mail.mt_note")

    @api.model
    def _gz_montar(self, unidade, vinculo, titular_form, dependentes_form, novos,
                   sem_email_motivo, foto_conta=b"", conta_no_nome=False, papel=False,
                   versao_familia=None, feito=None):
        """Monta o pedido do Editar. Onda 3, T2: o QUE acontece é do núcleo —
        `vinculo._gz_aplicar_alteracao(mudancas)["plano"]` (trava a família, refaz a prévia com o
        limite, as trocas e a quarentena, confere a versão da família): `aditivo` →
        `_gz_termo_aditivo`, `excluir` → `_gz_rc_termo_exclusao`, `incluir` → `_gz_incluir`. O
        balcão cuida do que só ele tem (pedido, foto da conta, papel, celular, avisos).

        T3 (D2, O3T3A): o núcleo já gravou, na mesma transação, o que muda SEM termo (endereço,
        sexo, grafia do nome), com o evento e a nota. Só isso = nenhum pedido e nenhum termo
        (devolve o pedido VAZIO); misto = o resto vai para a assinatura como antes, sem as linhas
        livres no aditivo. `feito` (dicionário, opcional) recebe `livres` (o antes → depois
        gravado)."""
        Adesao = self.env["gz.clinica.adesao"]
        # BUG-06/C12: de novo na gravação (a prévia pode ser de antes do falecimento informado)
        self._gz_recusar_inclusao_titular_falecido(vinculo, novos)
        titular = vinculo.paciente_id.sudo()
        cpf = so_digitos(titular.vat)
        lido_form = self._gz_mudancas_do_form(vinculo, unidade, titular_form, dependentes_form,
                                              novos, sem_email_motivo, previa=False)
        lido = lido_form["lido"]
        if not lido["resumo"] and not lido_form["nomes"]:
            raise UserError(_("Nada mudou: inclua um dependente ou corrija um dado para continuar."))
        # FR15: a troca e o limite conferidos ANTES de gerar qualquer termo (a conta do núcleo, a
        # mesma da inclusão); e o papel obrigatório quando há exclusão e a assinatura eletrônica
        # desses termos está desligada
        aplicado = vinculo.sudo()._gz_aplicar_alteracao(
            lido_form["mudancas"], versao=versao_familia or None, origem="balcao")
        plano = aplicado["plano"]
        separado = self._gz_separar_livres(lido, aplicado.get("sem_termo"))
        if feito is not None:
            feito["livres"] = aplicado.get("dados_livres_gravados") or []
        if not (plano.get("aditivo") or plano.get("excluir") or plano.get("incluir")):
            # D2: só dado livre — já gravado; nada a assinar, nenhum pedido. O aditivo ainda em
            # assinatura (de antes) gravaria por cima na assinatura: esse pedido primeiro
            aberto = Adesao._gz_em_curso(cpf=cpf)
            if aberto and aberto.sudo().gz_rc_aditivo:
                raise UserError(_("Já existe um pedido em andamento deste titular (%s). Resolva "
                                  "esse pedido antes de editar o contrato.") % aberto.name)
            return Adesao.browse()
        excluir = {int(vid): motivo for vid, motivo in (plano.get("excluir") or {}).items()}
        incluir = [{c: v for c, v in pessoa.items() if c != "paciente_existente_id"}
                   for pessoa in plano.get("incluir") or []]
        uc_nova = (plano.get("aditivo") or {}).get("uc") or {}
        if excluir and not self.env["gz.recepcao.saida"]._gz_eletronica() and not papel:
            raise UserError(TEXTO_PAPEL_OBRIGATORIO)
        if uc_nova:
            if not foto_conta:
                raise UserError(_("A UC mudou: tire a foto da conta de luz nova (no nome do "
                                  "titular) antes de enviar. Ela muda quem paga."))
            if not conta_no_nome:
                raise UserError(_("Confirme que a conta de luz nova está no nome do titular. Se "
                                  "não estiver, fale com o gestor."))
        aberto = Adesao._gz_em_curso(cpf=cpf)
        if aberto and aberto.company_id != unidade:
            raise UserError(TEXTO_OUTRA_UNIDADE)
        if aberto:
            raise UserError(_("Já existe um pedido em andamento deste titular (%s). Resolva esse "
                              "pedido antes de editar o contrato.") % aberto.name)
        if not papel and not celular_do_cadastro(titular.phone):
            raise UserError(_("O titular está sem celular com WhatsApp no cadastro: o termo iria "
                              "para o celular dele. Se ele está aqui, use \"Imprimir para "
                              "assinar aqui\"."))
        tem_aditivo = "aditivo" in plano
        criado = Adesao._gz_pedido_novo(
            cpf, vinculo.convenio_id, unidade,
            valores={"pagina": ORIGEM_EDITAR, "gz_rc_aditivo": tem_aditivo,
                     "gz_rc_exclusao": bool(excluir)},
            identificada=True, celular=so_digitos(titular.phone)[-11:], autor=self.env.user,
            sem_celular=bool(papel))
        if criado["erro"]:
            raise UserError(criado["erro"])
        pedido = criado["adesao"].with_env(self.env)
        if pedido.tipo != "inclusao" or pedido.titular_vinculo_id != vinculo:
            raise UserError(_("Não deu para abrir o contrato deste titular. Fale com o gestor."))
        pedido.write({"gz_rc_preenchido": True, "gz_rc_preenchido_por_id": self.env.uid})
        motivo = " ".join(sem_email_motivo.split()) if isinstance(sem_email_motivo, str) else ""
        if motivo and not titular.email:
            # R4e: o motivo fica registrado (o próximo Editar o traz preenchido)
            pedido.sudo().write({"t_sem_email_motivo": motivo[:SEM_EMAIL_MOTIVO_MAX]})
        if uc_nova:
            self._gz_guardar_conta_nova(pedido, foto_conta)
        original = self._gz_contrato_assinado(vinculo)
        termos = self.env["gz.contrato"]
        aditivo = self.env["gz.contrato"]
        if tem_aditivo:
            # os DADOS do aditivo são os do plano do núcleo; os rótulos e o "antes → depois" do
            # anexo, as palavras do balcão (as mesmas de antes)
            # D2: as linhas que mudaram sem termo não entram no aditivo
            dados = dict(plano["aditivo"], rotulos=[
                r if r != ROTULO_UC else "UC" for r in separado["rotulos_aditivo"]])
            aditivo = vinculo.with_company(unidade)._gz_termo_aditivo(
                dados, separado["resumo_aditivo"], original=original)
            termos |= aditivo
        exclusao = self.env["gz.contrato"]
        if excluir:
            familia = self._gz_familia(vinculo)
            saem = familia.filtered(lambda v: v.id in excluir)
            motivos = "; ".join(dict.fromkeys(dict(MOTIVOS_SAIDA)[m] for m in excluir.values()))
            exclusao = pedido._gz_rc_termo_exclusao(saem, motivos)
            # E5: a ação do motor no termo; S2d (sabatina do dono): sai um e entra outro no MESMO
            # pedido = a troca no mesmo termo (sem a multa própria de quem sai; quem entra fica
            # com o tempo que faltava, na aprovação: `action_aprovar`). REAUD-2 (C3): só quem sai
            # EM PAR — cada entrada, uma saída, a de maior multa (a regra única do núcleo)
            pares = saem._gz_pares_da_troca(saem, len(incluir or []))
            exclusao.sudo().write({"gz_motor_acao": "excluir",
                                   "gz_motor_motivo": (motivos or "")[:300],
                                   "gz_motor_troca_ids": [(6, 0, pares.ids)]})
            termos |= exclusao
        # item 8 (obra 0811, Q6): a parte de cada termo fica com o contato do CADASTRO (o termo
        # nasce assim, `termos.py`); o e-mail digitado não vai mais para ela nem para a cópia.
        for termo in termos:
            pedido.write(dict({"termo_ids": [(4, termo.id)]},
                              **({} if pedido.contrato_id else {"contrato_id": termo.id})))
            pedido._gz_canal_da_assinatura(termo)
            if papel:
                # FR15: o termo só como DOCUMENTO, para imprimir (o caminho do FR9)
                erros = pedido._gz_termo_para_papel(termo)
                if erros:
                    raise UserError(erros[0])
                continue
            termo.with_context(gz_adesao_id=pedido.id)._gz_termo_enviar_agora()
            if termo.envio_erro or termo.estado != "em_assinatura":
                raise UserError(_("O termo %(t)s não pôde ser gerado: %(e)s") % {
                    "t": termo.tipo_id.name or "", "e": termo.envio_erro or _(
                        "confira o modelo do termo.")})
        if termos:
            self.env["gz.recepcao.correcao"].sudo().create({
                "pedido_id": pedido.id, "empresa_id": unidade.id, "usuario_id": self.env.uid,
                "usuario_nome": self.env.user.sudo().name, "origem": "aditivo",
                "termo_antigo_ids": [(6, 0, original.ids)],
                "termo_novo_ids": [(6, 0, termos.ids)], "mudancas": separado["resumo_termos"]})
        if incluir:
            pedido._gz_incluir(incluir)
            if termos:
                pedido.write({"termo_ids": [(4, t.id) for t in termos]})
            self.env["gz.recepcao.contrato"]._gz_origem_no_crm(pedido)
        else:
            agora = fields.Datetime.now()
            pedido.write({"estado": "aguardando_assinatura", "enviada_em": agora,
                          "primeiro_envio_em": agora})
            pedido._gz_encerrar_preenchendo(pedido._gz_outros_do_cpf(("identificada",)), pedido)
        empresa = pedido._gz_empresa()
        if papel:
            # FR15: nada vai ao celular — tudo é impresso e assinado aqui (o `_gz_avisar` do
            # pedido em papel já cala a pessoa; a nota diz o que fazer)
            pedido.sudo().message_post(body=_(
                "Editar contrato salvo para assinatura em PAPEL por %s: imprima os termos, o "
                "titular assina cada um e anexe a foto ou o PDF de cada papel assinado.")
                % self.env.user.name, subtype_xmlid="mail.mt_note",
                author_id=self.env.user.partner_id.id)
        elif termos:
            # Uma mensagem só, a da correção (com o link e o "Não pediu esta correção?").
            for envio in pedido.envio_ids.filtered(
                    lambda e: e.momento == "recebido" and e.estado in ESTADOS_ENVIO_ABERTOS):
                envio._gz_descartar(_("a mensagem do aditivo leva o link"))
            if empresa._gz_adesao_mensagem("corrigido_recepcao")["ativo"]:
                # FW1: o envio do aditivo/correção é clique da recepcionista — manual.
                pedido._gz_avisar("corrigido_recepcao", chave="corrigido_recepcao:editar:%s"
                                  % termos.sorted("id")[-1].id,
                                  contexto={"campos": "; ".join(
                                      separado["rotulos_aditivo"] + lido["rotulos_saida"])[:300]},
                                  imediato=True, manual=True)
        elif pedido._gz_termos_a_assinar() and empresa._gz_adesao_mensagem("recebido")["ativo"]:
            pedido._gz_avisar("recebido", chave="recebido:envio", imediato=True, manual=True)
        partes = []
        if aditivo:
            partes.append(_("aditivo %(a)s (%(r)s)") % {
                "a": aditivo.name, "r": ", ".join(separado["rotulos_aditivo"])})
        if separado["livres"]:
            partes.append(_("sem termo, já gravado: %s") % ", ".join(separado["rotulos_livres"]))
        if uc_nova:
            partes.append(_("troca de UC %(de)s → %(para)s (foto da conta nova no pedido)") % {
                "de": uc_nova.get("de") or "-", "para": uc_nova.get("para")})
        if exclusao:
            partes.append(_("termo de exclusão %(t)s (%(n)s dependente(s) saem quando o titular "
                            "assinar)") % {"t": exclusao.name, "n": len(excluir)})
        if incluir:
            partes.append(_("%s dependente(s) a incluir") % len(incluir))
        pedido.message_post(body=_("Editar contrato pela Gestão de Contratos, por %(u)s: %(p)s. O "
                                   "contrato atual vale até o titular assinar.") % {
                                       "u": self.env.user.name, "p": "; ".join(partes)},
                            author_id=self.env.user.partner_id.id, message_type="comment",
                            subtype_xmlid="mail.mt_note")
        return pedido


class GzClinicaAdesaoAditivo(models.Model):
    _inherit = "gz.clinica.adesao"

    def _gz_excede_limite(self, novos):
        """FR15: quem SAI neste mesmo pedido (o termo de exclusão do Editar) não conta no limite
        de dependentes de quem entra — a troca no teto do plano não cai mais em "conferência"."""
        self.ensure_one()
        saem = self.sudo()._gz_rc_exclusoes().dependente_vinculo_ids.filtered("ativo") \
            if self.sudo().gz_rc_exclusao else self.env["gz.clinica.paciente.convenio"]
        if saem and novos:
            return super()._gz_excede_limite(max(novos - len(saem), 0))
        return super()._gz_excede_limite(novos)

    def _gz_rc_aditivos(self):
        self.ensure_one()
        registro = self.sudo()
        return (registro.termo_ids | registro.contrato_id).filtered(
            lambda c: c.efeito == "aditivo")

    def _gz_rc_exclusoes(self):
        """Os termos de exclusão que a área gerou neste pedido (a saída vale ao assinar)."""
        self.ensure_one()
        registro = self.sudo()
        return (registro.termo_ids | registro.contrato_id).filtered(
            lambda c: c.efeito == "exclusao" and c.gz_rc_exclusao_motivo)

    def _gz_rc_termos_editar(self):
        """Os termos do "Editar contrato" que valem ao ser assinados (aditivo e exclusão)."""
        return self._gz_rc_aditivos() | self._gz_rc_exclusoes()

    def _gz_rc_do_editar(self):
        """O pedido é do "Editar contrato" com termo que vale ao assinar (aditivo e/ou exclusão)."""
        self.ensure_one()
        return bool(self.sudo().gz_rc_aditivo or self.sudo().gz_rc_exclusao)

    def _gz_rc_garantir_aditivo(self):
        """O aditivo (e o termo de exclusão) do pedido cancelado, recusado ou vencido sem nenhum
        assinado: nasce de novo, com as MESMAS mudanças (o termo novo do "Gerar novo termo" /
        "Reenviar")."""
        self.ensure_one()
        registro = self.sudo()
        novo = self.env["gz.contrato"]
        aditivos = registro._gz_rc_aditivos()
        if registro.estado not in ESTADOS_ABERTOS:
            return False
        if aditivos and not aditivos.filtered(lambda c: c.estado == "assinado") and not \
                aditivos.filtered(lambda c: c.estado not in TERMO_FORA
                                  and c.request_id.state != "vencido"):
            ultimo = aditivos.sorted("id")[-1]
            # item 8 (obra 0811): o termo refeito não leva o e-mail que o aditivo antigo trazia
            dados, resumo = aditivo_sem_email(ultimo.gz_aditivo_dados, ultimo.gz_aditivo_resumo)
            if dados:
                empresa = registro._gz_empresa()
                novo |= registro.titular_vinculo_id.with_company(empresa)._gz_termo_aditivo(
                    dados, resumo, original=ultimo.gz_aditivo_original_id)
        exclusoes = registro._gz_rc_exclusoes()
        if exclusoes and not exclusoes.filtered(lambda c: c.estado == "assinado") and not \
                exclusoes.filtered(lambda c: c.estado not in TERMO_FORA
                                   and c.request_id.state != "vencido"):
            ultima = exclusoes.sorted("id")[-1]
            saem = ultima.dependente_vinculo_ids.filtered("ativo")
            if saem:
                refeito = registro._gz_rc_termo_exclusao(saem, ultima.gz_rc_exclusao_motivo)
                # REAUD-2 (C3): o termo refeito leva os mesmos pares da troca
                refeito.sudo().write({"gz_motor_troca_ids": [
                    (6, 0, (ultima.sudo().gz_motor_troca_ids & saem).ids)]})
                novo |= refeito
        if not novo:
            return False
        for termo in novo:
            registro.write(dict({"termo_ids": [(4, termo.id)]},
                                **({"contrato_id": termo.id} if termo.efeito == "aditivo" else {})))
            registro._gz_canal_da_assinatura(termo)
            termo.with_context(gz_adesao_id=registro.id)._gz_termo_enviar_agora()
        anteriores = (aditivos | exclusoes)
        correcao = registro.gz_rc_correcao_ids.filtered(
            lambda c: c.origem == "aditivo" and c.termo_novo_ids & anteriores)[:1]
        self.env["gz.recepcao.correcao"].sudo().create({
            "pedido_id": registro.id, "empresa_id": registro.company_id.id,
            "usuario_id": self.env.uid, "usuario_nome": self.env.user.sudo().name,
            "origem": "aditivo",
            "termo_antigo_ids": [(6, 0, aditivos.mapped("gz_aditivo_original_id").ids)],
            "termo_novo_ids": [(6, 0, novo.ids)],
            "mudancas": resumo_sem_email(correcao.mudancas if correcao else (
                aditivos[-1:].gz_aditivo_resumo or []))})
        return novo

    def _gz_rc_so_aditivo(self):
        """O pedido é só o aditivo e/ou a exclusão (ninguém entra na família)."""
        self.ensure_one()
        return self._gz_rc_do_editar() and not self.dependente_ids.filtered(
            lambda l: l.situacao in LINHAS_DO_PEDIDO + ("incluido",))

    def _gz_rc_encerra_na_assinatura(self):
        """O pedido NÃO vai para a conferência: só o aditivo e/ou a exclusão, todos os termos
        assinados — ele se encerra sozinho (`_gz_avisar_em_aprovacao`)."""
        self.ensure_one()
        return self.estado == "pendente" and self._gz_rc_so_aditivo() \
            and not self._gz_termos_a_assinar() \
            and bool(self._gz_rc_termos_editar().filtered(lambda c: c.estado == "assinado"))

    def _gz_avisar_envio(self, assinado=False):
        """R4e (BAIXO da auditoria funcional R4): o aviso "… para aprovar" (notificação, e-mail
        "termo assinado", atividade "Conferir…" e WhatsApp à equipe) é de pedido que VAI para a
        conferência. O do aditivo/exclusão assinado se encerra sozinho: não avisa ninguém para
        aprovar (havia dois e-mails ao responsável e uma atividade fechada no mesmo instante)."""
        if assinado:
            sem_conferencia = self.sudo().filtered(lambda a: a._gz_rc_encerra_na_assinatura())
            return super(GzClinicaAdesaoAditivo, self - sem_conferencia)._gz_avisar_envio(
                assinado=assinado)
        return super()._gz_avisar_envio(assinado=assinado)

    def _gz_avisar_em_aprovacao(self):
        """O pedido só do aditivo (ou da exclusão), assinado: nada a conferir (ninguém entra na
        família; o efeito já aplicou) — encerra como aprovado, sem a mensagem "em aprovação". O
        efeito que falhou (a troca de UC que virou de outra família no meio do caminho) não se
        esconde: a nota diz, e o gestor tem a atividade "efeito pendente" no termo."""
        concluir = self.sudo().filtered(lambda a: a._gz_rc_encerra_na_assinatura())
        for rec in concluir:
            assinados = rec._gz_rc_termos_editar().filtered(lambda c: c.estado == "assinado")
            falhou = assinados.filtered(lambda c: c.efeito_estado == "falhou")
            rec.write({"estado": "concluida", "concluida_em": fields.Datetime.now(),
                       "termo_alerta": False, "aviso_falhou": False})
            if falhou:
                texto = _("%(t)s assinado(s) pelo titular, mas o sistema não conseguiu aplicar: "
                          "%(m)s O gestor tem a tarefa \"efeito pendente\" no termo.") % {
                    "t": ", ".join(falhou.mapped("name")),
                    "m": "; ".join(m for m in falhou.mapped("efeito_mensagem") if m)}
            elif rec._gz_rc_aditivos().filtered(lambda c: c.estado == "assinado"):
                texto = _("Aditivo %s assinado pelo titular: o contrato foi atualizado (plano, "
                          "permanência e multa não mudam).") % ", ".join(
                    rec._gz_rc_aditivos().filtered(lambda c: c.estado == "assinado").mapped("name"))
            else:
                texto = _("Termo de exclusão %s assinado pelo titular: o(s) dependente(s) saíram "
                          "do contrato.") % ", ".join(assinados.mapped("name"))
            rec.message_post(body=texto, message_type="notification", subtype_xmlid="mail.mt_note",
                             author_id=self.env.ref("base.partner_root").id)
        return super(GzClinicaAdesaoAditivo, self - concluir)._gz_avisar_em_aprovacao()

    def _gz_crm_aplicar(self):
        """O pedido só do aditivo (ou da exclusão) não é venda: não nasce lead no CRM."""
        if self._gz_rc_do_editar() and self._gz_rc_so_aditivo():
            return False
        return super()._gz_crm_aplicar()

    def action_aprovar(self):
        """No Odoo, o pedido só do aditivo não se aprova à mão: ele se encerra na assinatura.
        S2e (E5): aprovada a entrada de uma TROCA no mesmo termo, quem entra fica com o tempo que
        faltava a quem saiu (a regra do núcleo, `_gz_herdar_permanencia_da_troca`)."""
        for rec in self:
            if rec._gz_rc_so_aditivo():
                raise UserError(_("Este pedido é um aditivo: ele vale quando o titular o assina e "
                                  "se encerra sozinho. Não há nada a aprovar."))
        resultado = super().action_aprovar()
        self._gz_rc_herdar_da_troca()
        return resultado

    def _gz_rc_saidas_em_troca(self):
        """REAUD-2 (C3): quem já SAIU deste pedido em par com uma entrada (o termo de exclusão
        assinado, com os pares gravados nele) — a isenção deles depende de a entrada acontecer."""
        self.ensure_one()
        termos = self.sudo()._gz_rc_exclusoes().filtered(
            lambda c: c.gz_motor_troca_ids and c.estado == "assinado")
        return termos.gz_motor_troca_ids.filtered(lambda v: not v.ativo)

    def _gz_rc_herdar_da_troca(self):
        """S2e: na aprovação, quem entrou numa troca no mesmo pedido herda a permanência de quem
        saiu em par (a regra do núcleo). REAUD-2 (C3; decisão do dono de 15/12): cada entrada
        APROVADA isenta UMA saída (os pares de `_gz_pares_da_troca`); quem saiu em par sem
        entrada correspondente (aprovado com menos gente) paga a multa própria
        (`_gz_cobrar_multa_da_troca_desfeita`). Privado: o `sudo` não fica num método público
        (RPC)."""
        for rec in self.sudo():
            saiu = rec._gz_rc_saidas_em_troca()
            if not saiu:
                continue
            entram = rec.vinculo_ids.filtered(
                lambda v: v.ativo and v.tipo_titularidade == "dependente")
            pares = saiu._gz_pares_da_troca(saiu, len(entram))
            (saiu - pares)._gz_cobrar_multa_da_troca_desfeita(
                _("o pedido %s foi aprovado com menos gente entrando") % rec.name)
            entram._gz_herdar_permanencia_da_troca(pares)

    def _gz_encerrar(self, motivo, momento="cancelado", avisar=True, manual=False):
        """REAUD-2 (C3; decisão do dono de 15/12): o pedido da troca no mesmo termo RECUSADO ou
        ENCERRADO — a entrada não acontece, e quem já saiu em par (o termo de exclusão assinado)
        perde a isenção: a multa própria é cobrada (a regra do núcleo)."""
        trocas = {rec: rec._gz_rc_saidas_em_troca() for rec in self.sudo()
                  if rec.estado not in ("cancelada", "concluida")}
        resultado = super()._gz_encerrar(motivo, momento=momento, avisar=avisar, manual=manual)
        for rec, saiu in trocas.items():
            if saiu and rec.estado == "cancelada":
                saiu._gz_cobrar_multa_da_troca_desfeita(
                    _("o pedido %s foi recusado ou encerrado") % rec.name)
        return resultado
