import { _t } from '@web/core/l10n/translation';
import { rpc, RPCError } from '@web/core/network/rpc';
import { patch } from '@web/core/utils/patch';

import { PaymentForm } from '@payment/interactions/payment_form';

patch(PaymentForm.prototype, {

    setup() {
        super.setup();
        this.asaasPixModalElement = null;
        this.asaasPixModalInstance = null;
        this.asaasPixPollTimer = null;
    },

    async _prepareInlineForm(providerId, providerCode, paymentOptionId, paymentMethodCode, flow) {
        if (providerCode !== 'asaas_novo' || !['card', 'pix', 'boleto'].includes(paymentMethodCode)) {
            await super._prepareInlineForm(...arguments);
            return;
        }

        if (flow === 'token') {
            return;
        }
        this._setPaymentFlow('direct');

        if (paymentMethodCode !== 'card') {
            return;
        }

        const radio = document.querySelector('input[name="o_payment_radio"]:checked');
        const inlineFormValues = JSON.parse(radio.dataset.asaasInlineFormValues || '{}');
        const suffix = `${providerId}_${paymentOptionId}`;
        document.getElementById(`o_asaas_holder_name_${suffix}`).value ||= inlineFormValues.holder_name || '';
        document.getElementById(`o_asaas_cpf_cnpj_${suffix}`).value ||= inlineFormValues.cpf_cnpj || '';
        document.getElementById(`o_asaas_postal_code_${suffix}`).value ||= inlineFormValues.postal_code || '';
        document.getElementById(`o_asaas_phone_${suffix}`).value ||= inlineFormValues.phone || '';
        document.getElementById(`o_asaas_email_${suffix}`).value ||= inlineFormValues.email || '';
    },

    async _initiatePaymentFlow(providerCode, paymentOptionId, paymentMethodCode, flow) {
        if (providerCode !== 'asaas_novo' || !['card', 'pix', 'boleto'].includes(paymentMethodCode)) {
            await super._initiatePaymentFlow(...arguments);
            return;
        }

        const forcedFlow = 'direct';
        this._setPaymentFlow(forcedFlow);

        if (['pix', 'boleto'].includes(paymentMethodCode)) {
            this.asaasCardFormData = null;
            await super._initiatePaymentFlow(providerCode, paymentOptionId, paymentMethodCode, forcedFlow);
            return;
        }

        const radio = document.querySelector('input[name="o_payment_radio"]:checked');
        const providerId = Number(radio?.dataset.providerId || 0);
        const suffix = `${providerId}_${paymentOptionId}`;
        const fields = {
            holder_name: document.getElementById(`o_asaas_holder_name_${suffix}`)?.value?.trim(),
            card_number: document.getElementById(`o_asaas_card_number_${suffix}`)?.value?.replace(/\s+/g, ''),
            expiry_month: document.getElementById(`o_asaas_expiry_month_${suffix}`)?.value?.trim(),
            expiry_year: document.getElementById(`o_asaas_expiry_year_${suffix}`)?.value?.trim(),
            ccv: document.getElementById(`o_asaas_ccv_${suffix}`)?.value?.trim(),
            cpf_cnpj: document.getElementById(`o_asaas_cpf_cnpj_${suffix}`)?.value?.replace(/\D/g, ''),
            postal_code: document.getElementById(`o_asaas_postal_code_${suffix}`)?.value?.replace(/\D/g, ''),
            phone: document.getElementById(`o_asaas_phone_${suffix}`)?.value?.replace(/\D/g, ''),
            email: document.getElementById(`o_asaas_email_${suffix}`)?.value?.trim(),
            address_number: document.getElementById(`o_asaas_address_number_${suffix}`)?.value?.trim(),
            installments: document.getElementById(`o_asaas_installments_${suffix}`)?.value || '1',
        };
        const required = ['holder_name', 'card_number', 'expiry_month', 'expiry_year', 'ccv', 'cpf_cnpj', 'postal_code', 'phone', 'email'];
        if (required.some((field) => !fields[field])) {
            this._displayErrorDialog(_t('Dados incompletos'), _t('Preencha os dados do cartão para continuar.'));
            this._enableButton();
            return;
        }
        this.asaasCardFormData = fields;
        await super._initiatePaymentFlow(providerCode, paymentOptionId, paymentMethodCode, forcedFlow);
    },

    async _processDirectFlow(providerCode, paymentOptionId, paymentMethodCode, processingValues) {
        if (providerCode !== 'asaas_novo' || !['card', 'pix', 'boleto'].includes(paymentMethodCode)) {
            await super._processDirectFlow(...arguments);
            return;
        }

        try {
            if (paymentMethodCode === 'card') {
                await this.waitFor(rpc('/payment/asaas/payments', {
                    reference: processingValues.reference,
                    ...this.asaasCardFormData,
                }));
                window.location = '/payment/status';
            } else if (paymentMethodCode === 'pix') {
                const pixResponse = await this.waitFor(rpc('/payment/asaas/pix', {
                    reference: processingValues.reference,
                }));
                if (!pixResponse.pix_qrcode && !pixResponse.pix_qrcode_image) {
                    this._displayErrorDialog(
                        _t('Falha no pagamento'),
                        _t('O QR Code PIX nao foi retornado pelo Asaas.')
                    );
                    this._enableButton();
                    return;
                }
                this._enableButton();
                this._showAsaasPixModal(pixResponse, processingValues.reference);
            } else {
                await this.waitFor(rpc('/payment/asaas/boleto', {
                    reference: processingValues.reference,
                }));
                window.location = '/payment/status';
            }
        } catch (error) {
            if (error instanceof RPCError) {
                this._displayErrorDialog(_t('Falha no pagamento'), error.data.message);
                this._enableButton();
            } else {
                return Promise.reject(error);
            }
        }
    },

    _showAsaasPixModal(pixData, reference) {
        this._closeAsaasPixModal();

        const modalElement = document.createElement('div');
        modalElement.className = 'modal fade';
        modalElement.tabIndex = -1;
        modalElement.setAttribute('aria-hidden', 'true');
        modalElement.innerHTML = `
            <div class="modal-dialog modal-dialog-centered">
                <div class="modal-content">
                    <div class="modal-header">
                        <h5 class="modal-title">${_t('Pagamento via PIX')}</h5>
                        <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="${_t('Fechar')}"></button>
                    </div>
                    <div class="modal-body text-center">
                        <p class="text-muted mb-3">${_t('Escaneie o QR Code no app do banco ou copie o codigo PIX.')}</p>
                        ${pixData.pix_qrcode_image ? `
                            <img
                                src="data:image/png;base64,${pixData.pix_qrcode_image}"
                                alt="QR Code PIX"
                                style="max-width: 260px; width: 100%; height: auto;"
                                class="mb-3"
                            />
                        ` : ''}
                        ${pixData.pix_qrcode ? `
                            <label class="form-label text-start w-100">${_t('Codigo PIX (copia e cola)')}</label>
                            <textarea class="form-control mb-2" rows="4" readonly>${pixData.pix_qrcode}</textarea>
                            <button type="button" class="btn btn-outline-primary js_asaas_pix_copy">${_t('Copiar codigo PIX')}</button>
                        ` : ''}
                        <div class="alert alert-info mt-3 mb-0 text-start">
                            ${_t('Aguardando confirmacao do pagamento. Esta janela sera fechada automaticamente apos a confirmacao.')}
                        </div>
                    </div>
                </div>
            </div>
        `;

        document.body.appendChild(modalElement);
        this.asaasPixModalElement = modalElement;

        // O X usa data-bs-dismiss, que so responde quando o Bootstrap esta
        // controlando o modal. No caminho manual (sem window.bootstrap) nada
        // escutava esse atributo e o cliente ficava preso na tela.
        const fecharModal = () => this._closeAsaasPixModal();
        modalElement.querySelector('.btn-close')?.addEventListener('click', fecharModal);
        modalElement.addEventListener('click', (ev) => {
            if (ev.target === modalElement) {
                fecharModal();
            }
        });
        this._asaasPixEscHandler = (ev) => {
            if (ev.key === 'Escape') {
                fecharModal();
            }
        };
        document.addEventListener('keydown', this._asaasPixEscHandler);

        const copyButton = modalElement.querySelector('.js_asaas_pix_copy');
        const pixCodeField = modalElement.querySelector('textarea');
        copyButton?.addEventListener('click', async () => {
            if (!pixCodeField?.value) {
                return;
            }
            await navigator.clipboard.writeText(pixCodeField.value);
            copyButton.textContent = _t('Codigo copiado');
        });

        if (window.bootstrap?.Modal) {
            this.asaasPixModalInstance = new window.bootstrap.Modal(modalElement, {
                backdrop: true,
                keyboard: true,
            });
            modalElement.addEventListener('hidden.bs.modal', () => this._closeAsaasPixModal());
            this.asaasPixModalInstance.show();
        } else {
            modalElement.style.display = 'block';
            modalElement.classList.add('show');
            document.body.classList.add('modal-open');

            const backdrop = document.createElement('div');
            backdrop.className = 'modal-backdrop fade show';
            backdrop.dataset.asaasPixBackdrop = '1';
            document.body.appendChild(backdrop);
        }

        this._startAsaasPixPolling(reference);
    },

    _startAsaasPixPolling(reference) {
        this._stopAsaasPixPolling();
        // Intervalo de 5s (era 3s) e, acima de tudo, uma trava para nao
        // sobrepor consultas: antes, se o servidor demorasse mais que o
        // intervalo, as chamadas se empilhavam e cada uma ocupava um
        // worker. Com poucos workers isso derruba o site inteiro.
        this.asaasPixPollBusy = false;
        this.asaasPixPollStart = Date.now();
        this.asaasPixPollTimer = window.setInterval(async () => {
            if (this.asaasPixPollBusy || document.hidden) {
                return;
            }
            // Teto de 20 minutos. Uma aba esquecida aberta nao pode
            // consultar o servidor para sempre.
            if (Date.now() - this.asaasPixPollStart > 20 * 60 * 1000) {
                this._stopAsaasPixPolling();
                return;
            }
            this.asaasPixPollBusy = true;
            try {
                const status = await rpc('/payment/asaas/status', { reference });
                if (['authorized', 'done'].includes(status.tx_state)) {
                    this._stopAsaasPixPolling();
                    this._closeAsaasPixModal();
                    window.location = '/payment/status';
                }
            } catch (error) {
                console.warn('Falha ao consultar status PIX Asaas.', error);
            } finally {
                this.asaasPixPollBusy = false;
            }
        }, 5000);
    },

    _stopAsaasPixPolling() {
        this.asaasPixPollBusy = false;
        if (this.asaasPixPollTimer) {
            window.clearInterval(this.asaasPixPollTimer);
            this.asaasPixPollTimer = null;
        }
    },

    _closeAsaasPixModal() {
        this._stopAsaasPixPolling();

        if (this._asaasPixEscHandler) {
            document.removeEventListener('keydown', this._asaasPixEscHandler);
            this._asaasPixEscHandler = null;
        }
        this.asaasPixModalInstance?.hide();
        this.asaasPixModalInstance = null;

        if (this.asaasPixModalElement) {
            this.asaasPixModalElement.remove();
            this.asaasPixModalElement = null;
        }

        document.body.classList.remove('modal-open');
        document.querySelectorAll('[data-asaas-pix-backdrop="1"]').forEach((element) => element.remove());
    },
});