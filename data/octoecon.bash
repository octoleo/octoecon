# Bash completion for octoecon.
_octoecon()
{
    local cur=${COMP_WORDS[COMP_CWORD]} prev=${COMP_WORDS[COMP_CWORD-1]}
    local options='-h --help'
    COMPREPLY=()
    if (( COMP_CWORD == 1 )); then
        options+=' --version configure run enable disable start stop restart status logs'
    else
        case "${COMP_WORDS[1]}" in
            configure|run)
                case "$prev" in
                    --host)
                        mapfile -t COMPREPLY < <(compgen -A hostname -- "$cur")
                        return 0 ;;
                    --port|--interval|--timeout|--stale-after) return 0 ;;
                esac
                options+=' --host --port --interval --timeout --stale-after --raw --no-raw'
                if [[ ${COMP_WORDS[1]} == run ]]; then options+=' --once'; fi ;;
            enable|disable) options+=' --now' ;;
            logs) options+=' -f --follow' ;;
        esac
    fi
    mapfile -t COMPREPLY < <(compgen -W "$options" -- "$cur")
}
complete -F _octoecon octoecon
