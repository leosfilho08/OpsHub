/* Bibliotecas que a tela carrega só quando precisa (loadScript): o terminal, o editor de código e o captcha escolhido pelo administrador. */
interface Window {
  Terminal: any;
  FitAddon: any;
  OpsEditor: any;
  grecaptcha: any;
  hcaptcha: any;
  turnstile: any;
}
