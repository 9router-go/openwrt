### A local binary path holding an '=' survives the ipk-bins guard

`make ipk-bins` read the right-hand side of every `IPK_ARCHES` entry after the
last '=', while `IPK_ARCH_ARGS` and `tools/ipkbuild`'s `-arch` split cut at the
first one. A local binary path that holds an '=' (a filename may legally carry
one) was therefore refused by the recipe as an asset name — `x86_64=dist/bin=a`
answered the guard with `a` — while `make -n ipk` handed ipkbuild the whole RHS.
The recipe now cuts at the first '=', the same split the other two readers make.
