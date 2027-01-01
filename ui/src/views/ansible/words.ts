/* Sugestões do editor de playbooks: o que cabe em uma parte (play), em uma tarefa e os módulos mais usados. O Ansible aceita bem mais do que isto. */
const PLAY = {
  hosts: 'em quais servidores roda, como all',
  become: 'executar como administrador (true)',
  vars: 'valores usados no playbook',
  gather_facts: 'ler os dados do servidor antes',
  roles: 'papéis prontos',
  tasks: 'lista do que fazer, em ordem',
  handlers: 'tarefas que rodam só quando algo muda',
  serial: 'quantos servidores por vez',
};
const TASK = {
  name: 'descrição que aparece no log',
  when: 'só faz se a condição valer',
  loop: 'repete para cada item da lista',
  register: 'guarda o resultado em uma variável',
  notify: 'avisa um handler quando mudar',
  tags: 'etiqueta para rodar só esta parte',
  become: 'executar como administrador',
  changed_when: 'quando considerar que mudou',
  failed_when: 'quando considerar que falhou',
  ignore_errors: 'continua mesmo se falhar',
};
const MODULES = {
  package: 'instalar ou remover pacotes',
  apt: 'pacotes no Ubuntu e no Debian',
  dnf: 'pacotes no Fedora e no RHEL',
  copy: 'copiar um arquivo ou texto',
  template: 'copiar um modelo com variáveis',
  file: 'criar pasta, permissão ou link',
  lineinfile: 'garantir uma linha em um arquivo',
  service: 'ligar, parar ou reiniciar um serviço',
  systemd_service: 'serviço do systemd',
  user: 'criar ou mudar um usuário',
  cron: 'tarefa agendada',
  get_url: 'baixar um arquivo',
  git: 'trazer um repositório',
  unarchive: 'extrair um arquivo compactado',
  command: 'rodar um comando',
  shell: 'rodar um comando com |, > ou variáveis',
  uri: 'chamar um endereço HTTP',
  wait_for: 'esperar uma porta ou arquivo',
  reboot: 'reiniciar o servidor',
  debug: 'mostrar uma mensagem',
  assert: 'parar se algo não estiver certo',
};

const options = (words, after = ': ') => Object.entries(words).map(([label, detail]) => ({ label, detail, apply: label + after }));
const modules = Object.entries(MODULES).map(([name, detail]) => ({
  label: 'ansible.builtin.' + name,
  detail,
  apply: `ansible.builtin.${name}:`,
}));

/** Diz ao editor o que sugerir na posição do cursor. */
const playbookWords = groups => (before, above, asked) => {
  const hosts = before.match(/^\s*(?:- )?hosts:\s*([\w-]*)$/);
  if (hosts)
    return {
      from: before.length - hosts[1].length,
      options: [{ label: 'all', detail: 'todos os servidores' }, ...groups.map(([label, detail]) => ({ label, detail }))],
    };
  const word = before.match(/^(\s*)(- )?([\w.]*)$/);
  if (!word || (!word[3] && !asked)) return null;
  // depois de "tasks:" (ou de um papel, que é só tarefas), o que começa mais à direita é tarefa
  const depth = word[1].length + (word[2] ? 2 : 0);
  const inTask = depth > 2 && above.some(l => /^\s*(tasks|handlers|pre_tasks|post_tasks):/.test(l));
  return {
    from: before.length - word[3].length,
    options: inTask ? [...modules, ...options(TASK)] : options({ name: TASK.name, ...PLAY }),
    validFor: /^[\w.]*$/,
  };
};

const STARTER = `# O que fazer, em ordem. Antes de aplicar, rode em "Só mostrar o que mudaria".
- name: Preparar os servidores
  hosts: all
  become: true
  tasks:
    - name: Instalar os pacotes básicos
      ansible.builtin.package:
        name:
          - curl
          - htop
        state: present
`;

const EXAMPLES = [
  ['Instalar pacotes', STARTER],
  [
    'Conferir o disco',
    `- name: Avisar sobre disco cheio
  hosts: all
  tasks:
    - name: Ver o espaço livre
      ansible.builtin.command: df -h /
      register: disco
      changed_when: false

    - name: Mostrar o resultado
      ansible.builtin.debug:
        var: disco.stdout_lines
`,
  ],
  [
    'Criar um usuário',
    `- name: Criar um usuário para o time
  hosts: all
  become: true
  tasks:
    - name: Criar a conta
      ansible.builtin.user:
        name: suporte
        shell: /bin/bash
        groups: sudo
        append: true
`,
  ],
  [
    'Copiar um arquivo de configuração',
    `- name: Enviar uma configuração
  hosts: all
  become: true
  tasks:
    - name: Escrever o arquivo
      ansible.builtin.copy:
        dest: /etc/motd
        content: |
          Servidor cuidado pela Opsteira.
        mode: "0644"
`,
  ],
];

export { EXAMPLES, STARTER, playbookWords };
