### A relocatable object can no longer ship as the package binary

`elfIdentity` read EI_CLASS and e_machine only, so an ET_REL payload passed the
architecture guard: the class and machine matched, the package built, opkg installed it,
and the router could not exec it — the failure the guard exists to prevent. e_type
(`data[16] | data[17]<<8`) is now read too, and only ET_EXEC or ET_DYN are accepted. The
rejection names the type, e.g. `a relocatable object (ET_REL), but aarch64_generic needs
an executable (ET_EXEC or ET_DYN)`.