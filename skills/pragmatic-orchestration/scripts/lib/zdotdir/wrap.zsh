# Sourced by the four startup files beside it (see ../scrub_env.sh): reads the
# user's own file, then drops the keys it exported.
_porch_zd=${ZDOTDIR:-}
_porch_home=${PORCH_ORIG_ZDOTDIR:-$HOME}
[[ ${HISTFILE:-} == $_porch_zd/* ]] && HISTFILE=$_porch_home/${HISTFILE:t}
ZDOTDIR=$_porch_home
[[ -f $_porch_home/$_porch_file ]] && . $_porch_home/$_porch_file
ZDOTDIR=$_porch_zd
for _porch_name in ${(k)parameters[(R)*export*]}; do
  case $_porch_name in
    (*_KEY|*_TOKEN|*_SECRET|*_PASSWORD|AWS_BEARER_TOKEN*) unset $_porch_name ;;
  esac
done
unset _porch_name _porch_file _porch_home _porch_zd
