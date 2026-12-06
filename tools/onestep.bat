@rem for SN VGM files - one step to unpack, repack and compress
@rem won't work well on anything else, unless they have the same channel mapping
@rem tools must be on path
call vgm_psg2psg %1
call prepare4sn %1_ton00.60hz %1_ton01.60hz %1_ton02.60hz %1_noi03.60hz %1.snpsg
del %1_ton00.60hz
del %1_ton01.60hz
del %1_ton02.60hz
del %1_noi03.60hz
call vgmcomp2 -sn %1.snpsg %1.sbf
