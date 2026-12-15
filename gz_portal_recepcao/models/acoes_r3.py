# -*- coding: utf-8 -*-
"""Os atos do R3 sobre um pedido em andamento: **Corrigir** (o associado está no balcão) e
**Devolver ao associado** (ele corrige pelo link do celular e assina de novo) — guia §4; protótipo
"Corrigir dados" e "Devolver para o associado corrigir"; parecer 08 §4 ("quando corrigir, quando
devolver").

Os dois passam pelo esqueleto de todo ato da área (`_gz_fazer`: a trava do pedido ANTES de tudo, o
código de ato, o savepoint, mensagens só pela fila) e pela **versão vista**: o pedido que mudou
desde que a página abriu (o associado assinou, outra recepcionista corrigiu) é recusado com "o
pedido mudou" — nunca um termo novo por cima de uma assinatura que a recepção não viu (E2, ordem A).

* **Corrigir** chama a correção de sempre (`_gz_salvar_edicao`, gancho H6, com a marca do servidor
  da área): a MESMA validação do site (CPF do dependente por idade, F7), o termo novo COMPLETO e a
  regra de vigência (`correcao.py`, `substituido.py`). O CPF e o celular do titular nunca entram
  (o formulário não os tem; o servidor nem os lê). UC mudou → a foto da conta NOVA é obrigatória
  (capturada pelo gancho H1). "Como confirmou?" é obrigatório e vai para o registro da correção e
  para o histórico. A mensagem "Pedido corrigido pela recepção" (H7) sai NA HORA (o associado está
  no balcão), com "Não pediu esta correção? Avise a recepção".
* **Devolver** marca o pedido (sai de "Para conferir", vai para "Esperando — Reassinatura") e manda
  a mensagem "devolvido" (H7) com o que corrigir. O associado corrige pelo link (código no celular
  do pedido); a mesma regra de vigência vale para a correção dele.
"""
import base64

from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica_adesao.models.adesao import so_digitos
from odoo.addons.gz_clinica_adesao.models.edicao import ESTADOS_ABERTOS, LINHAS_DO_PEDIDO
from odoo.addons.gz_clinica_adesao.models.higiene import sem_invisiveis, texto_seguro

from .acoes import MOTIVO_MAXIMO, MOTIVO_MINIMO, TEXTO_SAIU
from .adesao_campos import MARCA_CAPTURA
from .correcao import COMO_CONFIRMOU, MARCA_CORRECAO

TEXTO_MUDOU_CORRECAO = ("O pedido mudou desde que você abriu a correção (o associado assinou ou "
                        "mandou algo, ou outra pessoa mexeu nele). Abra de novo e confira antes de "
                        "corrigir.")
#: os dados do titular que a recepção corrige (o CPF NUNCA: não está aqui)
CAMPOS_CORRIGIR_TITULAR = ("nome", "nascimento", "cep", "endereco", "numero", "complemento",
                           "bairro", "cidade", "uf", "uc")
#: obra 0811 (O7 do dono, 08/11 22:22): o contato do CADASTRO NOVO antes da assinatura — o celular e
#: o e-mail entram pelo `slot_corrigir_contato` (o termo refeito vai ao contato novo; os links e
#: códigos do anterior caem: `gz_clinica_adesao`, `_gz_contato_da_correcao`). Ausentes do
#: formulário = não mudam.
CAMPOS_CORRIGIR_CONTATO = ("celular", "email")
#: os do dependente (protótipo: nome e nascimento; e o CPF por idade)
CAMPOS_CORRIGIR_DEPENDENTE = ("nome", "data_nascimento", "cpf")
CAMPOS_LINHA_DO_SITE = ("id", "nome", "data_nascimento", "cpf", "sexo", "parentesco", "nome_mae",
                        "nome_pai")


class GzRecepcaoAcaoR3(models.AbstractModel):
    _inherit = "gz.recepcao.acao"

    # ── o formulário ───────────────────────────────────────────────────
    @api.model
    def _gz_pode_corrigir(self, pedido):
        """(pode, por que não) — Corrigir e Devolver valem para o pedido em andamento da área."""
        if pedido.estado not in ESTADOS_ABERTOS:
            return False, TEXTO_SAIU
        if pedido.gz_rc_aditivo or pedido.gz_rc_exclusao:
            return False, self.env._("Este pedido é um aditivo (Editar contrato): para mudar, "
                                     "refaça pelo \"Editar contrato\" depois de resolver este.")
        if pedido._gz_troca_a_confirmar():
            # PRD §5-J (obra 0811)
            return False, self.env._("Este pedido tem troca de celular a confirmar: resolva antes "
                                     "em \"Resolver antes de aprovar\", com o documento.")
        return True, ""

    @api.model
    def _gz_corrigir_form(self, pedido):
        """O que o formulário "Corrigir dados" mostra, preenchido com o pedido como está."""
        registro = pedido.sudo()
        cadastro = registro.tipo == "cadastro"
        titular = {}
        if cadastro:
            titular = {"nome": registro.t_nome or "", "nascimento": str(registro.t_nascimento or ""),
                       "cep": registro.t_cep or "", "endereco": registro.t_endereco or "",
                       "numero": registro.t_numero or "", "complemento": registro.t_complemento or "",
                       "bairro": registro.t_bairro or "", "cidade": registro.t_cidade or "",
                       "uf": registro.t_uf or "", "uc": registro.t_uc or ""}
        dependentes = []
        for linha in registro.dependente_ids.filtered(lambda l: l.situacao in LINHAS_DO_PEDIDO):
            pagina = linha._gz_para_pagina()
            dependentes.append({"id": linha.id, "nome": pagina["nome"],
                                "data_nascimento": pagina["data_nascimento"],
                                "cpf": pagina["cpf"]})
        # FR4 (auditoria funcional do r3, S.3-3; decisão do conselho): o pedido de antes da FN1
        # sem e-mail não se corrigia (a regra do site exige o e-mail, e o Corrigir não edita
        # e-mail — DECISÃO 6). Fica o "Não tem e-mail" com o motivo (A8, a regra do balcão).
        sem_email = cadastro and not registro.t_email and not registro.t_sem_email_motivo
        return {"cadastro": cadastro, "titular": titular, "dependentes": dependentes,
                "uc_atual": registro.t_uc or "", "pedir_sem_email": sem_email,
                "contato": self._gz_corrigir_contato_form(pedido)}

    @api.model
    def _gz_corrigir_contato_form(self, pedido):
        """Obra 0811 (O7): o contato que o `slot_corrigir_contato` mostra — `{"pode", "celular",
        "email", "motivo"}`. `pode`: cadastro novo que o titular ainda não assinou (a edição é
        livre); senão `motivo` diz por onde muda."""
        registro = pedido.sudo()
        from odoo.addons.gz_clinica.models.contato import celular_para_tela
        dados = {"pode": False, "celular": celular_para_tela(registro.celular or "") or "",
                 "email": registro.t_email or "", "motivo": ""}
        if registro.tipo != "cadastro":
            dados["motivo"] = self.env._(
                "Celular e e-mail não mudam aqui: use Atualizar contato, na ficha da família.")
        elif registro._gz_titular_ja_assinou():
            from odoo.addons.gz_clinica_adesao.models.edicao import TEXTO_CONTATO_DEPOIS_DE_ASSINADO
            dados["motivo"] = self.env._(TEXTO_CONTATO_DEPOIS_DE_ASSINADO)
        else:
            dados["pode"] = True
        return dados

    @api.model
    def _gz_corrigir_dados(self, pedido, titular_form, dependentes_form):
        """(titular, dependentes, sem_email_motivo, celular) no formato da correção do site: o que
        veio do formulário SÓ nos campos que a recepção corrige; o resto, como o pedido está.
        `celular`: o celular novo (O7) ou None (o formulário não trouxe o campo: não muda)."""
        registro = pedido.sudo()
        titular = None
        celular = None
        if registro.tipo == "cadastro":
            salvos = registro._gz_dados_salvos()["dados"]
            titular = dict(salvos)
            for campo in CAMPOS_CORRIGIR_TITULAR:
                valor = (titular_form or {}).get(campo)
                if isinstance(valor, str):
                    titular[campo] = valor.strip()
            # obra 0811 (O7): o e-mail e o celular, só quando o formulário os traz (o slot)
            email = (titular_form or {}).get("email")
            if isinstance(email, str) and email.strip():
                titular["email"] = email.strip()
            valor = (titular_form or {}).get("celular")
            if isinstance(valor, str) and valor.strip():
                celular = valor.strip()
        dependentes = []
        por_id = {}
        for item in dependentes_form or []:
            try:
                por_id[int(item.get("id"))] = item
            except (TypeError, ValueError, AttributeError):
                raise UserError(self.env._("O pedido mudou nesta página. Recarregue e tente de "
                                           "novo.")) from None
        atuais = registro.dependente_ids.filtered(lambda l: l.situacao in LINHAS_DO_PEDIDO)
        if set(por_id) - set(atuais.ids):
            raise UserError(self.env._("O pedido mudou nesta página. Recarregue e tente de novo."))
        for linha in atuais:
            pagina = linha._gz_para_pagina()
            dados = {campo: pagina.get(campo) for campo in CAMPOS_LINHA_DO_SITE}
            for campo in CAMPOS_CORRIGIR_DEPENDENTE:
                valor = por_id.get(linha.id, {}).get(campo)
                if isinstance(valor, str):
                    dados[campo] = valor.strip()
            dependentes.append(dados)
        sem_email = registro.t_sem_email_motivo or None if not registro.t_email else None
        if titular and titular.get("email") and not registro.t_email:
            sem_email = None            # O7: o e-mail novo, digitado agora
        elif registro.tipo == "cadastro" and not registro.t_email and not sem_email:
            motivo = (titular_form or {}).get("motivo_email")
            motivo = " ".join(motivo.split()) if isinstance(motivo, str) else ""
            if not motivo:
                # Antes da regra do site (que mascararia o exemplo do e-mail como "•••"): o que a
                # recepção precisa fazer, dito claro.
                raise UserError(self.env._(
                    "Este pedido não tem e-mail. Escreva o e-mail da pessoa, ou marque \"Não tem "
                    "e-mail\" e escreva o motivo."))
            sem_email = motivo
        return titular, dependentes, sem_email, celular

    @api.model
    def _gz_corrigir_previa(self, pedido, titular_form, dependentes_form):
        """(mudanças, "") — o antes → depois que a confirmação mostra — ou ([], erro)."""
        try:
            titular, dependentes, sem_email, celular = self._gz_corrigir_dados(
                pedido, titular_form, dependentes_form)
            # a prévia é da equipe: dados inteiros (política única de máscara, 27/10/2026)
            mudancas = pedido.with_context(gz_dados_inteiros=True)._gz_rc_mudancas_propostas(
                dependentes, titular, sem_email, autor=self.env.user, celular=celular)
        except UserError as erro:
            from .acoes import texto_do_erro
            return [], texto_do_erro(erro)
        if not mudancas:
            return [], self.env._("Altere pelo menos um campo para continuar. Ex.: corrija o "
                                  "sobrenome.")
        if self._gz_uc_mudou(mudancas):
            try:
                self._gz_conferir_uc_nova(pedido, titular, previa=True)
            except UserError as erro:
                return [], str(erro.args[0])
        return mudancas, ""

    @api.model
    def _gz_conferir_uc_nova(self, pedido, titular, previa=False):
        """R4b (regra do dono): a UC corrigida não pode ter outro titular ativo (qualquer convênio
        e unidade) nem outro pedido aberto. `previa` (R4f, R4e-I1): no "revisar", conta no teto e
        registra a recusa (`_gz_uc_conferir_na_previa`)."""
        from .editar import TEXTO_UC_OUTRA_FAMILIA
        uc = so_digitos((titular or {}).get("uc") or "")
        if not uc:
            return
        Editar = self.env["gz.recepcao.editar"]
        cpf = so_digitos(pedido.cpf or "")
        if previa:
            Editar._gz_uc_conferir_na_previa(pedido.company_id,
                                             lambda: Editar._gz_uc_ocupada(
                                                 uc, cpf, convenio=pedido.sudo().convenio_id))
        elif Editar._gz_uc_ocupada(uc, cpf, convenio=pedido.sudo().convenio_id):
            raise UserError(TEXTO_UC_OUTRA_FAMILIA)

    @staticmethod
    def _gz_uc_mudou(mudancas):
        return any(m.get("quem") == "Titular" and m.get("rotulo") == "UC" for m in mudancas)

    # ── corrigir ───────────────────────────────────────────────────────
    @api.model
    def _gz_corrigir(self, ator, pedido, versao, titular_form, dependentes_form, como, foto_conta,
                     codigo):
        def fazer():
            pode, motivo = self._gz_pode_corrigir(pedido)
            if not pode:
                raise UserError(motivo)
            if not isinstance(versao, str) or versao != self._gz_versao(pedido):
                raise UserError(TEXTO_MUDOU_CORRECAO)
            confirmou = dict(COMO_CONFIRMOU).get(como)
            if not confirmou:
                raise UserError(self.env._("Diga como você confirmou o dado certo."))
            titular, dependentes, sem_email, celular = self._gz_corrigir_dados(
                pedido, titular_form, dependentes_form)
            mudancas = pedido._gz_rc_mudancas_propostas(dependentes, titular, sem_email,
                                                        autor=self.env.user, celular=celular)
            if not mudancas:
                raise UserError(self.env._("Altere pelo menos um campo para continuar."))
            if self._gz_uc_mudou(mudancas):
                self._gz_conferir_uc_nova(pedido, titular)
                if not foto_conta:
                    raise UserError(self.env._(
                        "A UC mudou: tire a foto da conta de luz nova (no nome do titular) antes "
                        "de gerar o termo. Ela muda quem paga."))
                pedido.with_context(**{MARCA_CAPTURA: MARCA}).gz_capturar_foto(
                    "foto_conta", base64.b64encode(foto_conta).decode())
            resultado = pedido.with_context(
                **{MARCA_CORRECAO: MARCA, "gz_rc_correcao_como": confirmou})._gz_salvar_edicao(
                dependentes, titular=titular, autor=self.env.user, sem_email_motivo=sem_email,
                celular=celular)
            if not resultado.get("mudou"):
                raise UserError(self.env._("Nada mudou no pedido."))
            # O associado está no balcão: a mensagem da correção sai já (o registro da fila é
            # antecipado; o texto e o link são montados no envio).
            # FW1: no modo restrito a mensagem da correção nasceu retida ("restrito"); o link de
            # reassinatura é o envio que a recepcionista pediu — `manual=True` só nele (os outros
            # avisos da edição continuam automáticos).
            envio = pedido.envio_ids.filtered(
                lambda e: e.momento == "corrigido_recepcao" and e.estado in ("pendente", "restrito")
            ).sorted("id")[-1:]
            if envio:
                pedido._gz_avisar("corrigido_recepcao", chave=envio.chave, imediato=True,
                                  manual=True)
            novo = pedido._gz_termo_para_assinar()
            # 28/10/2026 (dono): o código novo é exigência da correção, não tentativa do associado
            pedido._gz_liberar_codigos(self.env._("correção da recepção (%s)", self.env.user.name))
            self._gz_nota(pedido, self.env._(
                "%(u)s corrigiu na Gestão de Contratos (%(n)s alteração(ões); confirmado: %(c)s).%(t)s",
                u=self.env.user.name, n=len(mudancas), c=confirmou,
                t=(" " + self.env._("Termo novo %s: o assinado vale até ele ser assinado.",
                                     novo.name)) if novo else ""))
            return {"campo": "%d alteração(ões)" % len(mudancas)}
        return self._gz_fazer(ator, pedido, "corrigiu", codigo, fazer)

    # ── devolver ao associado ──────────────────────────────────────────
    @api.model
    def _gz_devolver_texto(self, motivo):
        texto = " ".join(sem_invisiveis(motivo if isinstance(motivo, str) else "").split())
        if len(texto) < MOTIVO_MINIMO:
            raise UserError(self.env._("Escreva o que o associado precisa corrigir (pelo menos 10 "
                                       "letras): é o que ele vai ler."))
        # o que vai na mensagem: sem CPF, telefone, e-mail ou link digitado (a máscara da gaveta)
        return texto_seguro(texto[:MOTIVO_MAXIMO], MOTIVO_MAXIMO)

    @api.model
    def _gz_devolver(self, ator, pedido, versao, motivo, codigo):
        def fazer():
            pode, por_que = self._gz_pode_corrigir(pedido)
            if not pode:
                raise UserError(por_que)
            if not isinstance(versao, str) or versao != self._gz_versao(pedido):
                raise UserError(TEXTO_MUDOU_CORRECAO)
            texto = self._gz_devolver_texto(motivo)
            if not pedido._gz_destino_whatsapp():
                raise UserError(self.env._("Este pedido não tem celular: ligue para o associado."))
            agora = fields.Datetime.now()
            pedido.write({"gz_rc_devolvido_em": agora, "gz_rc_devolvido_por_id": self.env.uid,
                          "gz_rc_devolvido_motivo": texto})
            # FW1: "Devolver ao associado" manda o texto que a recepcionista escreveu — manual.
            pedido._gz_avisar("devolvido", chave="devolvido:%s" % fields.Datetime.to_string(agora),
                              contexto={"motivo": texto}, manual=True)
            # 28/10/2026 (dono): corrigir pede código novo — não gasta o limite do associado
            pedido._gz_liberar_codigos(self.env._("devolução da recepção (%s)", self.env.user.name))
            self._gz_nota(pedido, self.env._(
                "%(u)s devolveu ao associado pela Gestão de Contratos, para corrigir: %(m)s O "
                "termo assinado continua valendo até ele corrigir e assinar de novo.",
                u=self.env.user.name, m=texto if texto.endswith(".") else texto + "."),
                comentario=True)
            return {}
        return self._gz_fazer(ator, pedido, "devolveu", codigo, fazer)

    @api.model
    def _gz_devolver_previa(self, pedido):
        return self._gz_previa(pedido, "devolvido", {"motivo": "[o que você escrever]"})

