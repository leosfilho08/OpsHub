/* Bibliotecas que a tela carrega só quando precisa (loadScript): o terminal, o editor de código, o globo dos acessos e o captcha escolhido pelo administrador. */
interface Window {
  Terminal: any;
  FitAddon: any;
  OpsEditor: any;
  OpsGlobe: any;
  grecaptcha: any;
  hcaptcha: any;
  turnstile: any;
}
