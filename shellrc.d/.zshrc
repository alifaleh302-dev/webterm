# webterm zsh startup file (loaded through ZDOTDIR, no global rc files).
# Kept intentionally tiny: zsh must start in a few milliseconds.

autoload -Uz colors 2>/dev/null && colors 2>/dev/null
setopt PROMPT_SUBST interactive_comments hist_ignore_dups share_history

HISTFILE=~/.zsh_history
HISTSIZE=5000
SAVEHIST=5000

PROMPT='%F{blue}┌──(%B%F{green}rashed%f%b%F{blue}㉿%B%F{green}kali%f%b%F{blue})-[%B%F{cyan}%~%f%b%F{blue}]%f
%F{blue}└─%B%F{green}%(!.#.$)%f%b '
RPROMPT=''

if [ -n "$WEBTERM_TITLE" ]; then
  printf '\033]0;%s\007' "$WEBTERM_TITLE"
fi

alias ll='ls -alF --color=auto'
alias la='ls -A --color=auto'
alias ..='cd ..'
alias gs='git status -sb'
alias grep='grep --color=auto'

# minimal, fast completion setup
if [ -n "$ZSH_VERSION" ]; then
  autoload -Uz compinit
  compinit -C -d "${ZDOTDIR:-$HOME}/.zcompdump" 2>/dev/null
  zstyle ':completion:*' menu select
  zstyle ':completion:*' matcher-list 'm:{a-zA-Z}={A-Za-z}'
fi

bindkey -e
bindkey '^[[A' up-line-or-search
bindkey '^[[B' down-line-or-search
