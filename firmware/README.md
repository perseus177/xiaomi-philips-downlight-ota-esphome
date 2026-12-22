# Stock firmware (third-party, for the OTA downgrade step)

This folder holds the **official Xiaomi/Philips** stock app image for the
`philips.light.downlight`, needed only for the `1.3.9_0024 → 1.3.0_0021`
over-the-air downgrade described in the top-level README.

**Where we got it:** downloaded from the
[**dgiese/dustcloud-documentation**](https://github.com/dgiese/dustcloud-documentation)
project (a community archive of Xiaomi device firmware and documentation),
from the path `philips.light.downlight/firmware/1.3.0_0021/`. We did not
build or modify it; the bytes are identical to upstream (verify by the MD5
below).

**It is not our firmware.** It is Xiaomi/Philips proprietary firmware,
redistributed here only so the documented procedure keeps working if the
original source goes away. All rights belong to the respective owners.

| file | size | MD5 |
|---|---|---|
| `1.3.0_0021/fdbb4a0b68b2d340c9d7615984f0a09b_upd_philips.light.downlight.bin` | 388968 | `fdbb4a0b68b2d340c9d7615984f0a09b` |

The MD5 is also the filename, so this copy is self-verifying:

    md5sum firmware/1.3.0_0021/fdbb4a0b68b2d340c9d7615984f0a09b_upd_philips.light.downlight.bin

**Origin (pinned):** [dgiese/dustcloud-documentation @ `4cac501`](https://github.com/dgiese/dustcloud-documentation/blob/4cac50162ba039b87178c58d7412250b1317aff4/philips.light.downlight/firmware/1.3.0_0021/fdbb4a0b68b2d340c9d7615984f0a09b_upd_philips.light.downlight.bin),
unchanged there since 2018-12-15. If you are a rights holder and want this
copy removed, open an issue.
