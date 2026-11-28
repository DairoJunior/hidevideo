#!/bin/zsh
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
hidez_download_dir="${0:A:h}"
python3 "$hidez_download_dir/baixar-instaladores.py"
hidez_download_status=$?
if [[ -t 0 ]]; then
  print ""
  print "Pressione Return para fechar esta janela."
  read -r hidez_download_reply
fi
exit "$hidez_download_status"
