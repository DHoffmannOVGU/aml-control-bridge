import { ContainerModule } from '@theia/core/shared/inversify';
import { GettingStartedWidget } from '@theia/getting-started/lib/browser/getting-started-widget';
import { AboutDialog, AboutDialogProps } from '@theia/core/lib/browser/about-dialog';
import { AmlGettingStartedWidget } from './aml-getting-started-widget';
import { AmlAboutDialog } from './aml-about-dialog';
import { PRODUCT_NAME } from './aml-branding';
import '../../src/browser/style/aml-product.css';

export default new ContainerModule((bind, unbind, isBound, rebind) => {
    // The getting-started widget factory resolves GettingStartedWidget, so rebinding swaps in ours.
    bind(AmlGettingStartedWidget).toSelf();
    rebind(GettingStartedWidget).toService(AmlGettingStartedWidget);
    rebind(AboutDialog).to(AmlAboutDialog).inSingletonScope();
    rebind(AboutDialogProps).toConstantValue({ title: PRODUCT_NAME });
});
