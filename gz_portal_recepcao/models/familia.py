# -*- coding: utf-8 -*-
"""Obra 0811 (lote R-FAM) — a FICHA DA FAMÍLIA e o que mora nela (O2; PRD §2.1, PRD-1; §5-C a §5-F).

PRD-1: a busca do topo não levava a "uma pessoa", e as funções novas (2ª via, CPF, falecimento,
gestor) são da PESSOA, não do pedido. A ficha da família é a tela de destino, fora do menu como a ficha
de conferência: `GET /recepcao/contratos/familia/<vínculo do TITULAR>` (CD-V5).

Tudo depois da porta (`gz.recepcao.porta._gz_familia`: o vínculo do TITULAR de um convênio desta
unidade — o MESMO domínio da busca do topo, `consultas.py`; senão o 404 neutro), em `sudo`, com a
unidade da sessão. Ao template vai um dicionário de chaves fixas, com o texto pronto e o dado inteiro
(D-V8): o template não lê registro.

* Contato (D3): celular e e-mail inteiros, etiquetas e "Atualizar contato" (a gaveta do R-SEG);
* Família (D4): cada pessoa, "Fez 18 sem CPF" (CD-10) e "Completar CPF" (Q5: chama o núcleo);
* Contratos desta família (item 15, BUG-05): os termos com o estado escrito
  (`gz_clinica_adesao/models/familia_termos.py`), "Baixar" e "Enviar ao associado";
* "Registrar para o gestor" (item 16a, BUG-06): o registro com protocolo
  (`gz.clinica.registro.gestor`), também a partir de um pedido (a ficha de conferência).

Os atos que gravam seguem o esqueleto da área: código de ato (contra o duplo clique), a trava do
vínculo do titular (ou do pedido, pelo `_gz_fazer` de sempre), savepoint e uma linha no registro.
"""
import base64
from datetime import timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain

from odoo.addons.gz_clinica_adesao.models import arquivos_pedido
from odoo.addons.gz_clinica_adesao.models.adesao import PARENTESCO, so_digitos
from odoo.addons.gz_clinica_adesao.models.cadastro import DOCS_MAX_BYTES
from odoo.addons.gz_clinica_adesao.models.edicao import ESTADOS_ABERTOS
from odoo.addons.gz_clinica_adesao.models.familia_termos import ESTADOS_A_ASSINAR
from odoo.addons.gz_clinica_adesao.models.higiene import nome_seguro, primeiro_nome_seguro
from odoo.addons.gz_clinica_adesao.models.lembretes_recepcao import fez_18_em, maior_sem_cpf
from odoo.addons.gz_clinica_adesao.models.mensagens import ESTADOS_ENVIO_ABERTOS
from odoo.addons.gz_clinica.models.contato import celular_para_tela
from odoo.addons.gz_clinica_adesao.models.registro_gestor import data_escrita

from .acoes import TEXTO_RECARREGAR, texto_do_erro
from .consultas import celular_formatado, cpf_formatado, idade_em

#: os motivos que outras telas mandam ao "Registrar para o gestor" com outro nome (o L4: a recusa
#: da exclusão por multa ou permanência)
MOTIVO_APELIDO = {"isencao_multa": "multa"}
#: "Trocado em dd/mm" no cartão Contato (D3): a troca confirmada nos últimos 90 dias
TROCA_ETIQUETA_DIAS = 90

AREA = "/recepcao/contratos"
#: E6 / padrão 8 do PRD: "Contratos desta família" mostra os 5 mais recentes + "Ver todos ({n})"
TERMOS_NA_FICHA = 5
#: F2: no Meu dia, até 3 lembretes de CPF; o resto vira "+ {n} lembretes de CPF"
LEMBRETES_CPF_NO_DIA = 3
#: a ordem dos itens do "O que fazer agora" (F2: o "Lembrete" vai no fim)
#: depois de todo trabalho com pedido (o L2 põe os vencidos em 100…800) e dos lembretes de CPF:
#: é um aviso de configuração, não uma tarefa do balcão
ORDEM_LEMBRETE_CPF = 900
#: o "Para dizer à família" do falecimento (C5)
DIZER_NO_FALECIMENTO = ("Sentimos muito. Já registramos. O gestor da unidade fala com vocês até "
                        "%s sobre o convênio.")
#: F4
AJUDA_CPF = "É só preencher um dado que faltava: não gera termo novo e não manda mensagem."
TEXTO_FALTA_FOTO_CPF = "Falta a foto do documento com o CPF."


def pessoas_rotulo(quantas):
    """D4 / PRD §7.16: "Família (1 pessoa)", "Família (3 pessoas)" — nunca "1 pessoas"."""
    return "Família (%d %s)" % (quantas, "pessoa" if quantas == 1 else "pessoas")


def anos_texto(anos):
    return "" if anos is None else ("%d ano" % anos if anos == 1 else "%d anos" % anos)


class GzRecepcaoPortaFamilia(models.AbstractModel):
    _inherit = "gz.recepcao.porta"

    @api.model
    def _gz_familia(self, ator, vinculo_id):
        """O vínculo do TITULAR `vinculo_id` de um convênio DESTA unidade — o mesmo domínio da busca
        do topo (o convênio da unidade, ou o sem unidade, que vale em todas) — ou vazio. Ativo ou
        não: o contrato cancelado e o falecido também abrem (o selo diz)."""
        env = self._gz_ambiente(ator.unidade)
        Vinculo = env["gz.clinica.paciente.convenio"]
        if not ator.unidade or not isinstance(vinculo_id, int):
            return Vinculo.browse()
        return Vinculo.search(
            Domain("id", "=", vinculo_id) & Domain("tipo_titularidade", "=", "titular")
            & Domain("convenio_id.convenio_company_id", "in", [ator.unidade.id, False]), limit=1)


class GzContratoFamiliaArea(models.Model):
    _inherit = "gz.contrato"

    def _gz_familia_selo(self, empresa):
        """A vigência da correção é da área (`substituido.py`): o termo já trocado por um corrigido
        e assinado é "Substituído em dd/mm" (E2; PRD-10)."""
        termo = self.sudo()
        if termo.estado == "assinado" and termo.gz_rc_vigencia == "substituido":
            quando = self._gz_familia_quando(termo.gz_rc_substituido_em, empresa, "%d/%m")
            return {"texto": ("Substituído em %s" % quando) if quando else "Substituído",
                    "tom": "neutro"}
        return super()._gz_familia_selo(empresa)


class GzRecepcaoFamilia(models.AbstractModel):
    _name = "gz.recepcao.familia"
    _description = "Gestão de Contratos: a ficha da família (só pelo servidor)"

    # ── endereços ──────────────────────────────────────────────────────
    @api.model
    def _gz_url(self, vinculo, destaque=None):
        """O endereço da ficha da família de `vinculo` (de um dependente: a família do titular dele,
        com a linha dele em destaque — D6). Para a busca do topo (L2) e os slots."""
        titular = vinculo.sudo()._gz_vinculo_titular_da_familia() if vinculo else vinculo
        if not titular:
            return ""
        url = "%s/familia/%d" % (AREA, titular.id)
        destaque = destaque or (vinculo if vinculo and vinculo != titular else None)
        return "%s?pessoa=%d" % (url, destaque.id) if destaque else url

    # ── quem é da família ──────────────────────────────────────────────
    @api.model
    def _gz_pessoas(self, titular):
        """Os vínculos da família na ordem da ficha: o titular e os dependentes ativos ou em
        conferência (quem já saiu não aparece)."""
        dependentes = self.env["gz.clinica.paciente.convenio"]._gz_vinculos_familia(
            titular.paciente_id, titular.convenio_id, incluir_pendentes=True).sudo().sorted("id")
        return titular.sudo() | dependentes

    @api.model
    def _gz_pessoa(self, titular, vinculo_id):
        """O vínculo `vinculo_id` se é de alguém desta família (ou vazio)."""
        return self._gz_pessoas(titular).filtered(lambda v: v.id == vinculo_id)

    @api.model
    def _gz_relacao(self, vinculo):
        """"Titular", o parentesco da linha do pedido que incluiu a pessoa, ou "Dependente"."""
        if vinculo.tipo_titularidade == "titular":
            return "Titular"
        linha = self.env["gz.clinica.adesao.dependente"].sudo().search(
            [("vinculo_id", "=", vinculo.id)], order="id desc", limit=1)
        return dict(PARENTESCO).get(linha.parentesco) or "Dependente"

    @api.model
    def _gz_pedido_aberto(self, unidade, titular):
        """O pedido em andamento desta família nesta unidade (o "Ver o andamento" do topo)."""
        return self.env["gz.clinica.adesao"].sudo().search(
            [("titular_vinculo_id", "=", titular.id), ("company_id", "=", unidade.id),
             ("estado", "in", list(ESTADOS_ABERTOS))], order="id desc", limit=1)

    @api.model
    def _gz_ultimo_pedido(self, unidade, titular):
        """O pedido mais novo da família que a gaveta "Histórico e notas" abre (aberto, ou resolvido
        nos 30 dias da aba Concluídos)."""
        Consulta = self.env["gz.recepcao.consulta"]
        dominio = Domain("titular_vinculo_id", "=", titular.id) & Domain.OR([
            Domain("company_id", "=", unidade.id) & Domain("estado", "in", list(ESTADOS_ABERTOS)),
            Consulta._gz_dominio_aba(unidade, "resolvidos")])
        return self.env["gz.clinica.adesao"].sudo().search(dominio, order="id desc", limit=1)

    # ── a ficha ────────────────────────────────────────────────────────
    @api.model
    def _gz_ficha(self, unidade, titular, destaque_id=None, todos=False):
        """Tudo o que a ficha da família mostra (chaves fixas)."""
        titular = titular.sudo()
        pessoa = titular.paciente_id
        hoje = unidade._gz_hoje()
        pedido = self._gz_pedido_aberto(unidade, titular)
        historico = self._gz_ultimo_pedido(unidade, titular)
        editar = self.env["gz.recepcao.editar"]._gz_url(titular, unidade)
        if pedido:
            principal = {"rotulo": "Ver o andamento", "url": "%s/pedido/%d" % (AREA, pedido.id)}
        elif editar:
            principal = {"rotulo": "Incluir ou tirar dependente", "url": editar}
        else:
            principal = None
        pessoas = self._gz_pessoas(titular)
        convenio = titular.convenio_id
        uc = titular.uc_id.numero or titular.numero_identificacao or ""
        partes = ["Titular"]
        if uc:
            partes.append("UC %s" % uc)
        partes.append(nome_seguro(convenio._gz_adesao_nome_publico() or convenio.name or ""))
        if titular.data_adesao:
            partes.append("desde %s" % titular.data_adesao.strftime("%d/%m/%Y"))
        contratos = self._gz_contratos(unidade, titular=titular, todos=todos)
        return {
            "id": titular.id,
            "nome": nome_seguro(pessoa.name or ""),
            "primeiro": primeiro_nome_seguro(pessoa.name or ""),
            "sub": " · ".join(p for p in partes if p),
            "selo": self._gz_selo(unidade, titular, pedido),
            "principal": principal,
            "historico_url": "%s/pedido/%d/historico" % (AREA, historico.id) if historico else "",
            "gestor_url": "%s/familia/%d/gestor" % (AREA, titular.id),
            "contato": self._gz_contato(unidade, titular),
            "pessoas": [self._gz_linha_pessoa(titular, v, hoje, destaque_id) for v in pessoas],
            "pessoas_rotulo": pessoas_rotulo(len(pessoas)),
            "contratos": contratos,
            "saida_url": "%s/saida" % AREA,
            # obra 2811 (F2.4): transferir = o registro para o gestor (a tela `/transferir` saiu);
            # a porta única (`porta_unica.py`) apaga este botão e põe os cartões por motivo
            "transferir_url": "%s/familia/%d/gestor" % (AREA, titular.id)
            if titular.ativo and len(pessoas) > 1 else "",
        }

    @api.model
    def _gz_selo(self, unidade, titular, pedido):
        """D1: "Contrato ativo" | "Em conferência" | "Cancelado em dd/mm" | "Falecido em dd/mm"."""
        pessoa = titular.paciente_id
        if pessoa.falecido:
            quando = pessoa.data_falecimento.strftime("%d/%m") if pessoa.data_falecimento else ""
            return {"texto": ("Falecido em %s" % quando) if quando else "Falecido",
                    "tom": "neutro"}
        if titular.ativo:
            return {"texto": "Contrato ativo", "tom": "ok"}
        if titular.aguardando_aprovacao or pedido:
            return {"texto": "Em conferência", "tom": "alerta"}
        desde = self.env["gz.recepcao.consulta"]._gz_inativo_desde(titular)
        return {"texto": ("Cancelado em %s" % desde.strftime("%d/%m")) if desde else "Cancelado",
                "tom": "neutro"}

    @api.model
    def _gz_contato(self, unidade, titular):
        """D3: o contato do cadastro, inteiro (o anterior nunca aparece aqui: Q13/CD-2)."""
        pessoa = titular.paciente_id.sudo()
        celular = celular_formatado(pessoa.phone or "")
        etiquetas = []
        if not celular:
            etiquetas.append({"texto": "Sem celular: termos em papel", "tom": "alerta"})
        elif pessoa._gz_adesao_numero_errado():
            etiquetas.append({"texto": "Número errado", "tom": "perigo"})
        troca = self.env["gz.clinica.contato.troca"].sudo().search(
            [("partner_id", "=", pessoa.id), ("estado", "=", "confirmada"),
             ("confirmada_em", ">=", fields.Datetime.now() - timedelta(days=TROCA_ETIQUETA_DIAS))],
            order="confirmada_em desc", limit=1)
        if troca:
            quando = pytz.utc.localize(troca.confirmada_em).astimezone(unidade._gz_fuso())
            etiquetas.append({"texto": "Trocado em %s" % quando.strftime("%d/%m"), "tom": "info"})
        return {"celular": celular, "email": pessoa.email or "", "etiquetas": etiquetas,
                "atualizar_url": self.env["gz.recepcao.contato"]._gz_url(titular, unidade)}

    @api.model
    def _gz_linha_pessoa(self, titular, vinculo, hoje, destaque_id=None):
        """D4: "{Nome} · {Relação} · {idade} anos · CPF {cpf}" (ou "Sem CPF"), com as etiquetas e o
        "Completar CPF"."""
        pessoa = vinculo.paciente_id
        cpf = cpf_formatado(pessoa.vat)
        etiquetas = []
        if pessoa.falecido:
            quando = pessoa.data_falecimento.strftime("%d/%m") if pessoa.data_falecimento else ""
            etiquetas.append({"texto": ("Falecido em %s" % quando) if quando else "Falecido",
                              "tom": "neutro"})
        elif pessoa.gz_msg_suspensa_em:
            etiquetas.append({"texto": "Falecimento informado: o gestor confirma",
                              "tom": "neutro"})
        elif maior_sem_cpf(pessoa, hoje):
            etiquetas.append({"texto": "Fez 18 sem CPF: peça na próxima visita", "tom": "alerta"})
        if not vinculo.ativo and vinculo.aguardando_aprovacao:
            etiquetas.append({"texto": "Entra: em conferência", "tom": "info"})
        if self._gz_saindo(titular, vinculo):
            etiquetas.append({"texto": "Sai: esperando assinatura", "tom": "alerta"})
        return {
            "id": vinculo.id,
            "nome": nome_seguro(pessoa.name or ""),
            "primeiro": primeiro_nome_seguro(pessoa.name or ""),
            "relacao": self._gz_relacao(vinculo),
            "idade": anos_texto(idade_em(pessoa.data_nascimento, hoje)),
            "cpf": cpf,
            "etiquetas": etiquetas,
            "cpf_url": "%s/familia/%d/cpf/%d" % (AREA, titular.id, vinculo.id)
            if not so_digitos(pessoa.vat) and pessoa._gz_recebe_mensagens() else "",
            "destaque": vinculo.id == destaque_id,
        }

    @api.model
    def _gz_saindo(self, titular, vinculo):
        """Há termo de exclusão desta pessoa esperando a assinatura do titular?"""
        if vinculo == titular:
            return False
        tipo = self.env.ref("gz_contratos_clinica.tipo_termo_exclusao", raise_if_not_found=False)
        if not tipo:
            return False
        return bool(self.env["gz.contrato"].sudo().search_count(
            [("tipo_id", "=", tipo.id), ("dependente_vinculo_ids", "in", vinculo.ids),
             ("estado", "in", list(ESTADOS_A_ASSINAR))], limit=1))

    # ── Contratos desta família (item 15) ──────────────────────────────
    @api.model
    def _gz_termos(self, titular=None, pedido=None):
        """Os termos da família: do vínculo do titular, ou do pedido (o cadastro sem vínculo)."""
        if titular:
            return titular.sudo()._gz_termos_da_familia()
        if pedido:
            return pedido.sudo()._gz_termos_da_familia()
        return self.env["gz.contrato"].sudo()

    @api.model
    def _gz_termo(self, termo_id, titular=None, pedido=None):
        """O termo `termo_id` se é desta família (BUG-05: a rota por termo confere a família; id
        forjado → vazio → 404 neutro)."""
        if not isinstance(termo_id, int):
            return self.env["gz.contrato"].sudo()
        return self._gz_termos(titular=titular, pedido=pedido).filtered(lambda t: t.id == termo_id)

    @api.model
    def _gz_contratos(self, unidade, titular=None, pedido=None, todos=False):
        """E1–E6: {"itens", "total", "mostrando", "todos_url"}; 5 mais recentes (todos com `todos`)."""
        termos = self._gz_termos(titular=titular, pedido=pedido)
        base = ("%s/familia/%d" % (AREA, titular.id)) if titular else (
            "%s/pedido/%d" % (AREA, pedido.id) if pedido else "")
        lista = termos if todos else termos[:TERMOS_NA_FICHA]
        itens = [self._gz_linha_termo(unidade, termo, base, titular=titular, pedido=pedido)
                 for termo in lista]
        return {"itens": itens, "total": len(termos),
                "mostrando": ("Mostrando %d de %d" % (len(lista), len(termos)))
                if len(lista) < len(termos) else "",
                "todos_url": "%s?todos=1" % base if titular and len(lista) < len(termos) else ""}

    @api.model
    def _gz_linha_termo(self, unidade, termo, base, titular=None, pedido=None):
        """E2/E3/E5: nome, detalhe, selo e o que dá para fazer com o termo."""
        termo = termo.sudo()
        selo = termo._gz_familia_selo(unidade)
        assinado = termo.estado == "assinado"
        baixar = assinado and bool(termo._gz_documento_final())
        copia = termo._gz_familia_copia() if baixar else {"pessoa": False, "bloqueio": ""}
        return {
            "id": termo.id, "numero": termo.name or "",
            "nome": termo._gz_familia_nome(),
            "detalhe": termo._gz_familia_detalhe(unidade),
            "selo": selo["texto"], "tom": selo["tom"],
            "baixar_url": "%s/termo/%d" % (base, termo.id) if baixar and base else "",
            "enviar_url": "%s/termo/%d/enviar" % (base, termo.id) if baixar and base else "",
            "enviar_bloqueio": copia["bloqueio"],
            "nao_pediu_url": "%s/termo/%d/nao_pediu" % (base, termo.id)
            if base and copia["pessoa"] and any(self._gz_copias_vivas(termo, copia["pessoa"]))
            else "",
            "andamento_url": self._gz_andamento_url(termo) if not assinado else "",
        }

    @api.model
    def _gz_andamento_url(self, termo):
        """E3: o termo à espera abre o andamento do pedido dele (ou o termo da saída)."""
        if termo.gz_rc_saida:
            return "%s/saida/%d" % (AREA, termo.id)
        pedido = self.env["gz.clinica.adesao"].sudo().search(
            ["|", ("termo_ids", "in", termo.ids), ("contrato_id", "=", termo.id)],
            order="id desc", limit=1)
        return "%s/pedido/%d" % (AREA, pedido.id) if pedido else ""

    @api.model
    def _gz_copias_vivas(self, termo, pessoa):
        """A 2ª via deste termo que ainda pode chegar ou abrir: a mensagem na fila e o link da
        cópia que vale (o "Não pediu esta cópia" derruba os dois)."""
        Envio = self.env["gz.clinica.adesao.envio"].sudo()
        envios = Envio.search([("momento", "=", "segunda_via"), ("partner_id", "=", pessoa.id),
                               ("chave", "=like", "segunda_via:%d:%%" % termo.id),
                               ("estado", "in", list(ESTADOS_ENVIO_ABERTOS))])
        copias = self.env["gz.clinica.adesao.copia"].sudo().search(
            [("contrato_id", "=", termo.id), ("partner_id", "=", pessoa.id),
             ("revogada_em", "=", False), ("expira_em", ">", fields.Datetime.now())])
        return envios, copias

    @api.model
    def _gz_enviar_copia(self, ator, titular, pedido, termo, codigo):
        """"Enviar ao associado" (A5/E4): a 2ª via à PESSOA que assinou, pelo momento `segunda_via`
        do N2b (o contato ATUAL do cadastro, um link próprio de 30 dias). O botão já nasce desligado
        com o porquê (E5); aqui confere de novo."""
        unidade = ator.unidade

        def fazer():
            copia = termo.sudo()._gz_familia_copia()
            if copia["bloqueio"]:
                raise UserError(copia["bloqueio"])
            Envio = self.env["gz.clinica.adesao.envio"].sudo()
            vez = Envio.search_count([("momento", "=", "segunda_via"),
                                      ("partner_id", "=", copia["pessoa"].id),
                                      ("chave", "=like", "segunda_via:%d:%%" % termo.id)]) + 1
            envio = self.env["gz.clinica.adesao"]._gz_avisar(
                "segunda_via", chave="segunda_via:%d:%d" % (termo.id, vez),
                pessoa=copia["pessoa"], empresa=unidade, manual=True, imediato=True,
                contexto={"contrato_id": termo.id})
            if envio.estado not in ESTADOS_ENVIO_ABERTOS:
                raise UserError(self.env._("A mensagem com a cópia está desligada nesta unidade: "
                                           "baixe e entregue impresso."))
            return {}
        return self._gz_ato(ator, titular, pedido, "enviar_copia", codigo, fazer)

    @api.model
    def _gz_nao_pediu(self, ator, titular, pedido, termo, codigo):
        """"Não pediu esta cópia": a mensagem que ainda não saiu é descartada e o link da cópia
        para de abrir (`gz.clinica.adesao.copia._gz_revogar_da_pessoa`, N2b)."""
        def fazer():
            pessoa = termo.sudo()._gz_familia_copia()["pessoa"]
            if not pessoa:
                raise UserError(self.env._("Este termo não tem cópia enviada."))
            envios, _copias = self._gz_copias_vivas(termo, pessoa)
            motivo = self.env._("o associado não pediu esta cópia (recepção, %s)",
                                self.env.user.name)
            for envio in envios:
                envio._gz_descartar(motivo)
            self.env["gz.clinica.adesao.copia"]._gz_revogar_da_pessoa(
                pessoa, motivo, contrato=termo, autor=self.env.user)
            return {}
        return self._gz_ato(ator, titular, pedido, "nao_pediu_copia", codigo, fazer)

    @api.model
    def _gz_baixar(self, ator, termo, origem=""):
        """(bytes, nome) do documento assinado de `termo` (a 2ª via), com a trilha: no `gz_sign`
        ("baixado"), ou, no papel, a nota no termo; e a linha do registro da área."""
        termo = termo.sudo()
        final = termo._gz_documento_final()
        if not final:
            return False, False
        from odoo.http import request
        ip = (request.httprequest.remote_addr or "") if request else ""
        texto = self.env._("Gestão de Contratos: 2ª via (%(o)s), por %(u)s (recepção)",
                           o=origem or termo.name or "", u=self.env.user.name)
        if termo.assinatura_meio == "papel" or not termo.request_id:
            termo.message_post(body=texto, subtype_xmlid="mail.mt_note")
        else:
            termo.request_id._gz_log("baixado", ip=ip, notas=texto)
        self.env["gz.recepcao.log"]._gz_registrar("baixou_contrato", empresa=ator.unidade,
                                                  campo=termo.name or "")
        nome = (final.get("nome") or "%s-assinado.pdf" % (termo.name or "termo")).replace("/", "-")
        return base64.b64decode(final["conteudo"]), nome

    # ── os registros para o gestor desta família ou pedido (o protocolo) ──
    @api.model
    def _gz_registros(self, unidade, titular=None, pedido=None):
        Registro = self.env["gz.clinica.registro.gestor"].sudo()
        dominio = Domain("company_id", "=", unidade.id)
        if titular:
            dominio &= Domain("vinculo_id", "=", titular.id) | Domain(
                "titular_id", "=", titular.paciente_id.id)
        elif pedido:
            dominio &= Domain("pedido_id", "=", pedido.id)
        else:
            return Registro
        return Registro.search(dominio, order="id desc", limit=20)

    # ── o esqueleto dos atos da família ────────────────────────────────
    @api.model
    def _gz_ato(self, ator, titular, pedido, ato, codigo, fazer, log=None):
        """Código de ato, a trava (do vínculo do titular ou do pedido), savepoint e — só quando
        `log` vem — uma linha do registro (sem atos novos: o registro para o gestor, a nota do CPF e
        a fila da 2ª via já são a trilha). Devolve {"ok", "repetido", "erro", ...}."""
        Ato = self.env["gz.recepcao.ato"]
        if not Ato._gz_valido(codigo):
            return {"ok": False, "repetido": False, "erro": TEXTO_RECARREGAR}
        if titular:
            self.env["gz.recepcao.editar"]._gz_travar_vinculo(titular)
        elif pedido:
            pedido._gz_travar_para_o_fato()
        try:
            with self.env.cr.savepoint():
                if not Ato._gz_marcar(codigo, ato, pedido or None):
                    return {"ok": True, "repetido": True, "erro": ""}
                resultado = dict(fazer() or {})
                campo = resultado.pop("campo", None)
                if log:
                    self.env["gz.recepcao.log"]._gz_registrar(
                        log, empresa=ator.unidade, pedido=pedido or None, campo=campo)
        except AccessError:
            return {"ok": False, "repetido": False,
                    "erro": "Não deu para fazer isto nesta família. Volte para a ficha."}
        except (UserError, ValidationError) as erro:
            return {"ok": False, "repetido": False, "erro": texto_do_erro(erro)}
        return dict(resultado, ok=True, repetido=False, erro="")

    # ── Registrar para o gestor (item 16a) ─────────────────────────────
    @api.model
    def _gz_janela_gestor(self, unidade, titular=None, pedido=None, motivo=None):
        """O que a janela "Registrar para o gestor" mostra (C1–C6)."""
        Registro = self.env["gz.clinica.registro.gestor"]
        motivo = MOTIVO_APELIDO.get(motivo, motivo)
        # quem a regra do modelo aceita (`_gz_pessoas_da_familia`): na separação, só dependentes
        pessoas = Registro._gz_pessoas_da_familia(titular or None, pedido or None)
        if motivo == "separacao":
            pessoas -= titular.paciente_id if titular else pedido.titular_id
        titular_pessoa = titular.paciente_id if titular else (pedido.titular_id if pedido else
                                                               self.env["res.partner"])
        opcoes = [{"id": p.id, "nome": nome_seguro(p.name or ""), "titular": p == titular_pessoa}
                  for p in pessoas.sorted(lambda p: (p != titular_pessoa, p.name or ""))]
        # Q50 (obra 0512): cada motivo com o PRAZO dele (1 dia útil na "Saída por engano"; 2 nos
        # outros) — a regra e a data são do registro (`_gz_motivos(empresa=…)`)
        motivos = Registro._gz_motivos(empresa=unidade)
        escolhido = motivo if motivo in [m["codigo"] for m in motivos] else ""
        return {
            "motivos": motivos,
            "escolhido": escolhido,
            "pessoas": opcoes,
            "dependentes": [o for o in opcoes if not o["titular"]],
            # V4 (conselho V3, PRD-1): sem responsável na unidade, o registro vai ao
            # administrador (`gz_clinica_adesao`) — a janela só avisa, não desliga mais
            "vai_ao_administrador": Registro._gz_vai_ao_administrador(unidade),
            # a data do motivo já escolhido (vazio: cada motivo mostra a sua)
            "data_resposta": next((m["data_resposta"] for m in motivos
                                   if m["codigo"] == escolhido), ""),
            "unidade": unidade._gz_adesao_nome_unidade(),
            "hoje": unidade._gz_hoje().isoformat(),
        }

    @api.model
    def _gz_registrar_gestor(self, ator, titular=None, pedido=None, motivo=None, frase=None,
                             pessoa_id=None, data=None, certidao=b"", codigo=None):
        """Grava o registro (o modelo do `gz_clinica_adesao` confere unidade, família, pessoa e a
        frase, manda a tarefa e o protocolo), com a trava e o código de ato da área. A certidão vai
        ao núcleo em base64."""
        unidade = ator.unidade
        Registro = self.env["gz.clinica.registro.gestor"]
        motivo = MOTIVO_APELIDO.get(motivo, motivo)

        def fazer():
            pessoa = self.env["res.partner"].sudo().browse(pessoa_id).exists() \
                if isinstance(pessoa_id, int) else self.env["res.partner"]
            dia = None
            if motivo == "falecimento" and data:
                try:
                    dia = fields.Date.to_date(data)
                except (TypeError, ValueError):
                    raise UserError(self.env._("Confira a data do falecimento.")) from None
            anexo = None
            if certidao:
                try:
                    arquivo, _tipo = arquivos_pedido.conferir_arquivo(certidao, True,
                                                                      DOCS_MAX_BYTES)
                except arquivos_pedido.ArquivoRecusado as recusa:
                    raise UserError(self.env["gz.clinica.adesao"]._gz_frase_arquivo_recusado(
                        recusa.motivo, "a foto da certidão", True)) from None
                anexo = base64.b64encode(arquivo)
            registro = Registro._gz_registrar(
                unidade, motivo, frase=frase or "", autor=self.env.user,
                vinculo=titular or None, pedido=pedido or None, pessoa=pessoa or None,
                falecimento_data=dia, certidao=anexo)
            return {"registro": registro}
        return self._gz_ato(ator, titular, pedido if not titular else None, "gestor", codigo,
                            fazer)

    @api.model
    def _gz_resultado_gestor(self, unidade, registro):
        """C7 (e C5 no falecimento): o protocolo grande e para onde a mensagem foi — o celular é o
        ATUAL do cadastro (a prova do registro nunca guarda o número: CD-2)."""
        registro = registro.sudo()
        if registro.mensagem_enfileirada:
            celular = celular_para_tela(registro.titular_id.phone or "")
            linha = "Mensagem registrada para envio ao %s%s." % (
                registro.mensagem, (": %s" % celular) if celular else "")
        else:
            porque = {"falecimento": "falecimento", "separacao": "separação"}.get(
                registro.motivo, "sem contato comprovado")
            linha = "Nenhuma mensagem foi enviada (%s): entregue este número à pessoa." % porque
        return {
            "protocolo": registro.name,
            "assunto": registro._gz_rotulo(),
            "enviado": registro.mensagem_enfileirada,
            "linha": linha,
            "dizer": DIZER_NO_FALECIMENTO % data_escrita(registro.responder_ate)
            if registro.motivo == "falecimento" else "",
            "data_resposta": data_escrita(registro.responder_ate),
        }

    # ── Transferir titularidade: a recepção prepara (O2B; C5, D7) ───────
    @api.model
    def _gz_janela_transferir(self, unidade, titular):
        """O que a janela "Transferir titularidade" mostra: os dependentes ativos que podem
        assumir, os motivos da recepção (óbito e separação: o "outro" é só do gestor, no Odoo) e o
        que vai acontecer (S6, as frases fixas — as do caso escolhido o gestor lê ao concluir)."""
        titular = titular.sudo()
        dependentes = self._gz_pessoas(titular).filtered(
            lambda v: v != titular and v.ativo and v.tipo_titularidade == "dependente")
        nome = nome_seguro(titular.paciente_id.name or "")
        return {
            "titular": nome,
            "dependentes": [{"id": v.id, "nome": nome_seguro(v.paciente_id.name or "")}
                            for v in dependentes],
            "motivos": [{"codigo": "obito", "titulo": "Óbito do titular",
                         "ajuda": "Anexe a certidão de óbito. O titular sai do convênio."},
                        {"codigo": "separacao", "titulo": "Separação",
                         "ajuda": "Anexe a declaração de separação."}],
            "o_que_acontece": [
                "%s deixa de ser titular" % nome,
                "quem você escolher assina antes (o termo assinado vai anexado)",
                "a conta de luz passa para o nome dele",
                "as trocas continuam contando (não zeram)",
                "o gestor confere os documentos e conclui; até lá, nada muda no contrato"],
        }

    @api.model
    def _gz_transferir_preparar(self, ator, titular, novo_id, motivo, antigo_fica, frase,
                                prova=b"", termo=b"", codigo=None):
        """Grava o pedido "a conferir" pelo núcleo (`gz.clinica.transferencia._gz_preparar`: a
        mesma conferência da conclusão; o gestor recebe a tarefa). Os arquivos passam pela
        conferência de sempre e vão ao núcleo em base64."""
        def anexo(bruto, rotulo):
            if not bruto:
                return False
            try:
                arquivo, _tipo = arquivos_pedido.conferir_arquivo(bruto, True, DOCS_MAX_BYTES)
            except arquivos_pedido.ArquivoRecusado as recusa:
                raise UserError(self.env["gz.clinica.adesao"]._gz_frase_arquivo_recusado(
                    recusa.motivo, rotulo, True)) from None
            return base64.b64encode(arquivo)

        def fazer():
            novo = self._gz_pessoa(titular, novo_id) if isinstance(novo_id, int) \
                else self.env["gz.clinica.paciente.convenio"]
            if not novo or novo == titular:
                raise UserError(self.env._("Escolha quem passa a ser o titular."))
            if motivo not in ("obito", "separacao"):
                raise UserError(self.env._("Escolha o motivo: óbito ou separação. Outro motivo, "
                                           "só o gestor."))
            pedido = self.env["gz.clinica.transferencia"]._gz_preparar(
                titular, novo, antigo_fica if antigo_fica in ("sai", "dependente") else "",
                motivo, frase if isinstance(frase, str) else "",
                anexo(prova, "a certidão ou a declaração"), "documento",
                anexo(termo, "o termo assinado"), "termo_novo_titular")
            return {"pedido": pedido}
        return self._gz_ato(ator, titular, None, "transferencia", codigo, fazer)

    # ── Completar CPF (Q5; BUG-09) ─────────────────────────────────────
    @api.model
    def _gz_janela_cpf(self, unidade, titular, vinculo):
        pessoa = vinculo.paciente_id
        primeiro = primeiro_nome_seguro(pessoa.name or "") or nome_seguro(pessoa.name or "")
        return {"vinculo_id": vinculo.id, "titular_id": titular.id, "primeiro": primeiro,
                "nome": nome_seguro(pessoa.name or ""), "ajuda": AJUDA_CPF,
                "tem_cpf": bool(so_digitos(pessoa.vat))}

    @api.model
    def _gz_completar_cpf(self, ator, titular, vinculo, cpf, foto, conferiu, codigo):
        """F5–F7: o CPF que faltava, com a foto do documento (em base64) e o "conferi" — pelo
        núcleo (`res.partner._gz_completar_cpf`: CPF válido, único, sem aditivo, sem mensagem)."""
        unidade = ator.unidade

        def fazer():
            if not foto:
                raise UserError(self.env._(TEXTO_FALTA_FOTO_CPF))
            if conferiu != "1":
                raise UserError(self.env._("Marque que conferiu o documento."))
            self._gz_gravar_cpf(vinculo, cpf, foto, unidade)
            return {}
        return self._gz_ato(ator, titular, None, "completou_cpf", codigo, fazer)

    @api.model
    def _gz_gravar_cpf(self, vinculo, cpf, foto, unidade):
        """O CPF que faltava na pessoa de `vinculo`, com a foto do documento (bytes do formulário):
        o arquivo conferido e a gravação do núcleo (`res.partner._gz_completar_cpf`: CPF válido,
        único, sem aditivo). Uma fonte para o "Completar CPF" e para a janela da saída assinada
        pelo próprio dependente (Q65, correção 2 da obra 0512)."""
        if not foto:
            raise UserError(self.env._(TEXTO_FALTA_FOTO_CPF))
        try:
            arquivo, _tipo = arquivos_pedido.conferir_arquivo(foto, True, DOCS_MAX_BYTES)
        except arquivos_pedido.ArquivoRecusado as recusa:
            raise UserError(self.env["gz.clinica.adesao"]._gz_frase_arquivo_recusado(
                recusa.motivo, "a foto do documento", True)) from None
        vinculo.paciente_id.sudo()._gz_completar_cpf(
            cpf if isinstance(cpf, str) else "", base64.b64encode(arquivo), self.env.user, unidade)

    # ── o "Lembrete" do Meu dia: Fez 18 sem CPF (CD-10; F2) ────────────
    @api.model
    def _gz_lembretes_cpf(self, unidade):
        """[{"nome", "titular", "url", "fez18"}] — os dependentes da unidade com 18+ sem CPF."""
        vinculos = self.env["gz.clinica.paciente.convenio"]._gz_dependentes_sem_cpf_maiores(unidade)
        itens = []
        for vinculo in vinculos:
            pessoa = vinculo.paciente_id
            itens.append({"nome": nome_seguro(pessoa.name or ""),
                          "titular": primeiro_nome_seguro(vinculo.titular_id.name or ""),
                          "url": self._gz_url(vinculo),
                          "fez18": fez_18_em(pessoa.data_nascimento)})
        return itens


class GzRecepcaoConsultaFamilia(models.AbstractModel):
    """Os ganchos de dados do visual novo (`models/ganchos_visual.py`, PLANO §5.3)."""
    _inherit = "gz.recepcao.consulta"

    @api.model
    def _gz_o_que_fazer(self, unidade):
        """F2 ("Lembrete" no fim do "O que fazer agora"). V4 (conselho V3, PRD-1): saiu o aviso
        diário "unidade sem gestor" — o registro, nesse caso, vai ao administrador."""
        itens = list(super()._gz_o_que_fazer(unidade))
        Familia = self.env["gz.recepcao.familia"]
        lembretes = Familia._gz_lembretes_cpf(unidade)
        for posicao, item in enumerate(lembretes[:LEMBRETES_CPF_NO_DIA]):
            itens.append({
                "ordem": ORDEM_LEMBRETE_CPF + posicao, "tom": "alerta", "selo": "Lembrete",
                "titulo": "Pedir o CPF de %s (fez 18 anos)" % item["nome"],
                "detalhe": ("Peça na próxima visita ou ligue para %s." % item["titular"])
                if item["titular"] else "Peça na próxima visita.",
                "url": item["url"] or None, "form": None})
        resto = len(lembretes) - LEMBRETES_CPF_NO_DIA
        if resto > 0:
            itens.append({
                "ordem": ORDEM_LEMBRETE_CPF + LEMBRETES_CPF_NO_DIA, "tom": "alerta",
                "selo": "Lembrete", "titulo": "+ %d %s de CPF" % (
                    resto, "lembrete" if resto == 1 else "lembretes"),
                "detalhe": "Dependentes que fizeram 18 anos sem CPF.", "url": None, "form": None})
        return itens

    @api.model
    def _gz_resultado_vinculo(self, vinculo, pedido):
        """L2 (a busca do topo): o "Ver a família" de cada resultado com vínculo (do dependente, a
        família do titular com a linha dele em destaque — D6) e o `vinculo_id` dos slots."""
        resultado = dict(super()._gz_resultado_vinculo(vinculo, pedido))
        resultado["vinculo_id"] = vinculo.id
        resultado["familia_url"] = self.env["gz.recepcao.familia"]._gz_url(vinculo)
        return resultado

    @api.model
    def _gz_ficha_extra(self, pedido):
        """O cartão "Contratos desta família" da ficha de conferência e do andamento (o slot
        `slot_ficha_familia`)."""
        extra = dict(super()._gz_ficha_extra(pedido))
        registro = pedido.sudo()
        unidade = registro._gz_empresa()
        Familia = self.env["gz.recepcao.familia"]
        titular = registro.titular_vinculo_id
        da_unidade = bool(titular) and titular.tipo_titularidade == "titular" \
            and titular.convenio_id.convenio_company_id.id in (unidade.id, False)
        if da_unidade:
            contratos = Familia._gz_contratos(unidade, titular=titular)
            familia_url = "%s/familia/%d" % (AREA, titular.id)
        else:
            contratos = Familia._gz_contratos(unidade, pedido=registro)
            familia_url = ""
        extra["familia"] = dict(contratos, familia_url=familia_url,
                                gestor_url="%s/pedido/%d/gestor" % (AREA, registro.id))
        return extra


class GzClinicaVinculoParentesco(models.Model):
    """CLI-8 (pacote 0811p, Q6): o parentesco do dependente para o núcleo (`_gz_parentesco`) — o da
    linha do pedido que o incluiu, a mesma fonte do `_gz_relacao` acima e do relatório de inclusão.
    Sem pedido (cadastro direto no Odoo): não se sabe (False)."""
    _inherit = "gz.clinica.paciente.convenio"

    def _gz_parentesco(self):
        self.ensure_one()
        if self.tipo_titularidade != "dependente":
            return super()._gz_parentesco()
        linha = self.env["gz.clinica.adesao.dependente"].sudo().search(
            [("vinculo_id", "=", self.id)], order="id desc", limit=1)
        return linha.parentesco or super()._gz_parentesco()
