# "Servidor" Ubuntu 24.04 com systemd + SSH, só para ensaiar o Ansible localmente.
# Não é idêntico a uma VPS (kernel e firewall são do seu computador): veja o capítulo 22 do manual (Ansible).
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      systemd systemd-sysv openssh-server sudo python3 ca-certificates iproute2 curl \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /run/sshd \
    && echo "ubuntu ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/ubuntu \
    && chmod 440 /etc/sudoers.d/ubuntu \
    && systemctl enable ssh
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
