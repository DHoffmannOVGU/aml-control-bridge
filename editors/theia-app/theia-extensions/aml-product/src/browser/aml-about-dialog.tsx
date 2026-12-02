import * as React from '@theia/core/shared/react';
import { injectable } from '@theia/core/shared/inversify';
import { AboutDialog } from '@theia/core/lib/browser/about-dialog';
import { AML_LOGO_URI, PRODUCT_NAME, PRODUCT_TAGLINE } from './aml-branding';

@injectable()
export class AmlAboutDialog extends AboutDialog {
    protected override renderHeader(): React.ReactNode {
        return <div className='aml-about'>
            <img src={AML_LOGO_URI} alt='' className='aml-logo' />
            <h3>{PRODUCT_NAME}</h3>
            <p>{PRODUCT_TAGLINE}</p>
            <p>Built on Eclipse Theia (EPL-2.0). AML Workbench code: MIT.</p>
        </div>;
    }
    protected override renderExtensions(): React.ReactNode {
        return <></>;
    }
}
