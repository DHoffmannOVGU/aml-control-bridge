import * as React from '@theia/core/shared/react';
import { injectable } from '@theia/core/shared/inversify';
import { GettingStartedWidget } from '@theia/getting-started/lib/browser/getting-started-widget';
import { AML_LOGO_URI, PRODUCT_NAME, PRODUCT_TAGLINE } from './aml-branding';

@injectable()
export class AmlGettingStartedWidget extends GettingStartedWidget {

    protected override renderHeader(): React.ReactNode {
        return <div className='gs-header aml-header'>
            <img src={AML_LOGO_URI} alt='' className='aml-logo' />
            <div>
                <h1>{PRODUCT_NAME}</h1>
                <div className='aml-tagline'>{PRODUCT_TAGLINE}</div>
            </div>
        </div>;
    }

    protected override renderHelp(): React.ReactNode {
        const cmd = (id: string, label: string) =>
            <div className='gs-action-container'>
                <a role='button' tabIndex={0} onClick={() => this.commandRegistry.executeCommand(id)}>{label}</a>
            </div>;
        return <div className='gs-section'>
            <h3 className='gs-section-header'><i className='codicon codicon-circuit-board'></i>AML toolchain</h3>
            {cmd('amlbridge.newBaseline', 'New AR APC baseline')}
            {cmd('amlbridge.validate', 'Validate a baseline')}
            {cmd('amlbridge.generate4diac', 'Generate a 4diac project')}
            {cmd('amlbridge.forteTest', 'Run the headless FORTE test')}
        </div>;
    }

    protected override renderVersion(): React.ReactNode {
        return <div className='gs-section'>
            <div className='gs-action-container'>
                <p className='aml-version'>Prototype {this.applicationInfo ? this.applicationInfo.version : ''} · placeholder name and artwork · built on Eclipse Theia</p>
            </div>
        </div>;
    }
}
